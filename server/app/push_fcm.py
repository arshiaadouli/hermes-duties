"""Android pushes through Firebase Cloud Messaging (HTTP v1, via firebase-admin)."""

import asyncio
import json
import logging
import warnings
from collections.abc import Sequence
from pathlib import Path

import firebase_admin
from firebase_admin import credentials, messaging
from google.auth.transport.requests import Request as GoogleAuthRequest

from .push import ACTION_CATEGORY, PushNotice, PushResult, PushTarget

logger = logging.getLogger(__name__)

# The channel the app creates; FCM shows the banner on it.
FCM_CHANNEL_ID = "messages"
# send_each_async takes at most 500 messages per call.
FCM_BATCH_SIZE = 500


def fcm_message(notice: PushNotice, token: str) -> messaging.Message:
    # FCM data values must be strings, so the picture links travel as one JSON string.
    data = {"message_id": notice.message_id}
    if notice.images:
        data["images"] = json.dumps(notice.images, separators=(",", ":"))
    banner = android_banner = None
    if notice.actionable:
        # A banner that FCM's `notification` block draws can't have buttons, so this one
        # is data-only and the app's expo-notifications builds the banner itself from
        # these keys: title, message (the text), categoryId (which buttons), channelId, tag.
        # The cost: no picture in the banner, since FCM only sends `image` with `notification`.
        data.update(
            title=notice.title,
            message=notice.body,
            categoryId=ACTION_CATEGORY,
            channelId=FCM_CHANNEL_ID,
            tag=notice.message_id,  # a repeat replaces the banner instead of stacking
        )
    else:
        banner = messaging.Notification(title=notice.title, body=notice.body)
        android_banner = messaging.AndroidNotification(
            channel_id=FCM_CHANNEL_ID,
            tag=notice.message_id,  # a repeat replaces the banner instead of stacking
            image=notice.image_url,  # Android downloads it itself; FCM allows up to 1 MB
        )
    # firebase-admin marks Message.token deprecated in favour of `fid` (Firebase
    # installation IDs). The app's token comes from expo-notifications, which gives an
    # FCM registration token, so `token` is the field that matches; FCM accepts it.
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Message.token is deprecated", category=DeprecationWarning)
        return messaging.Message(
            token=token,
            notification=banner,
            android=messaging.AndroidConfig(priority="high", notification=android_banner),
            data=data,
        )


def fcm_result(response) -> PushResult:
    """Map one firebase-admin SendResponse to a PushResult."""
    if response.success:
        return PushResult.ACCEPTED
    if isinstance(response.exception, messaging.UnregisteredError):
        return PushResult.TOKEN_DEAD
    return PushResult.FAILED


class FcmSender:
    def __init__(self, app: firebase_admin.App, timeout_seconds: float = 10) -> None:
        self._app = app
        self._timeout_seconds = timeout_seconds

    @classmethod
    def from_service_account(cls, path: Path, timeout_seconds: float = 10) -> "FcmSender":
        app = firebase_admin.initialize_app(
            credentials.Certificate(str(path)),
            {"httpTimeout": timeout_seconds},
            name="messagelistener-fcm",
        )
        return cls(app, timeout_seconds)

    async def _refresh_credential_off_loop(self) -> None:
        """firebase-admin's async send refreshes an expired OAuth token synchronously,
        which would freeze the whole server while Google answers (about hourly).
        Refresh it on a worker thread first, within the push timeout."""
        credential = getattr(self._app, "credential", None)
        if credential is None:
            return
        google_credential = credential.get_credential()
        if not google_credential.valid:
            await asyncio.wait_for(
                asyncio.to_thread(google_credential.refresh, GoogleAuthRequest()),
                self._timeout_seconds,
            )

    async def send(self, notice: PushNotice, targets: Sequence[PushTarget]) -> list[PushResult]:
        if targets:
            await self._refresh_credential_off_loop()
        results: list[PushResult] = []
        for start in range(0, len(targets), FCM_BATCH_SIZE):
            batch = targets[start : start + FCM_BATCH_SIZE]
            response = await messaging.send_each_async(
                [fcm_message(notice, t.token) for t in batch], app=self._app
            )
            for target, item in zip(batch, response.responses):
                result = fcm_result(item)
                if result is not PushResult.ACCEPTED:
                    logger.warning("FCM push to device %s: %s (%r)", target.device_id, result, item.exception)
                results.append(result)
        return results

    async def aclose(self) -> None:
        # delete_app closes firebase-admin's messaging service with asyncio.run(),
        # which can't run inside this event loop, so do it on a worker thread.
        # The app is unregistered before that cleanup runs, so a restart works
        # even if the cleanup itself fails.
        try:
            await asyncio.to_thread(firebase_admin.delete_app, self._app)
        except Exception:
            logger.debug("Firebase cleanup failed", exc_info=True)
