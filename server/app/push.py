"""Sending push notifications: Android through FCM, iPhone through APNs.

The Pusher splits one send by platform and hands each part to that
platform's sender. A platform without a configured sender is skipped, and a
sender that fails only fails its own platform's targets.
"""

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal, Protocol

logger = logging.getLogger(__name__)

Platform = Literal["android", "ios"]
ApnsEnvironment = Literal["development", "production"]

# FCM and APNs both cap a push at 4 KB; the full text stays in GET /messages.
BANNER_BODY_MAX_BYTES = 1000
ELLIPSIS = "…"

# The second type of notification has buttons. The push only names the buttons' category;
# the app registers each category's buttons under the same id (ACTION_CATEGORIES in
# mobile/src/notifications.js). A message about a notification names that notification's
# type (action_category below); this one is for a message about no notification, so change
# it together with the app's. No ":" or "-" in it.
ACTION_CATEGORY = "accept_decline"


def action_category(notification_slug: str | None) -> str:
    """The category of a message's buttons: the type of notification the message is about,
    which is the notification's slug with "_" for the "-" a category id can't have."""
    # str(): a slug typed in by hand as a number is still a name.
    return str(notification_slug).replace("-", "_") if notification_slug else ACTION_CATEGORY


@dataclass(frozen=True)
class PushTarget:
    device_id: str
    platform: Platform
    token: str
    apns_environment: ApnsEnvironment | None = None


@dataclass(frozen=True)
class PushNotice:
    message_id: str
    title: str
    body: str
    # Links to the message's pictures ("banner", "detail", "plate"); empty: no pictures.
    images: dict[str, str] = field(default_factory=dict)
    # The category of the banner's buttons (the second type of notification); None: no buttons.
    category: str | None = None

    @property
    def image_url(self) -> str | None:
        """The picture shown in the banner itself."""
        return self.images.get("banner")


class PushResult(StrEnum):
    ACCEPTED = "accepted"  # the push service took it for delivery
    TOKEN_DEAD = "token_dead"  # the push service says the app is gone from that phone
    FAILED = "failed"  # anything else; the token is kept
    SKIPPED = "skipped"  # no sender configured for that platform


class PushSender(Protocol):
    async def send(self, notice: PushNotice, targets: Sequence[PushTarget]) -> list[PushResult]:
        """One result per target, in the same order."""
        ...

    async def aclose(self) -> None: ...


def shorten_for_banner(text: str, max_bytes: int = BANNER_BODY_MAX_BYTES) -> str:
    """Cut text to at most max_bytes of UTF-8, ending with "…" if it was cut."""
    raw = text.encode()
    if len(raw) <= max_bytes:
        return text
    # Dropping a partial trailing character keeps the result valid text.
    return raw[: max_bytes - len(ELLIPSIS.encode())].decode(errors="ignore") + ELLIPSIS


class Pusher:
    def __init__(self, fcm: PushSender | None = None, apns: PushSender | None = None) -> None:
        self._senders: dict[Platform, PushSender | None] = {"android": fcm, "ios": apns}

    @property
    def fcm_enabled(self) -> bool:
        return self._senders["android"] is not None

    @property
    def apns_enabled(self) -> bool:
        return self._senders["ios"] is not None

    async def send(self, notice: PushNotice, targets: Sequence[PushTarget]) -> list[PushResult]:
        """Push to every target. Results come back in the same order as targets."""
        results = [PushResult.SKIPPED] * len(targets)

        async def send_platform(platform: Platform, sender: PushSender) -> None:
            indexes = [i for i, target in enumerate(targets) if target.platform == platform]
            if not indexes:
                return
            try:
                outcome = await sender.send(notice, [targets[i] for i in indexes])
            except Exception:
                logger.exception("Push to %d %s device(s) failed", len(indexes), platform)
                outcome = [PushResult.FAILED] * len(indexes)
            for i, result in zip(indexes, outcome):
                results[i] = result

        await asyncio.gather(*(send_platform(p, s) for p, s in self._senders.items() if s is not None))
        return results

    async def aclose(self) -> None:
        """Close every sender, even if closing one of them fails."""
        for platform, sender in self._senders.items():
            if sender is None:
                continue
            try:
                await sender.aclose()
            except Exception:
                logger.warning("Closing the %s push sender failed", platform, exc_info=True)

    @classmethod
    def from_settings(cls, settings) -> "Pusher":
        """Build each sender whose settings are present and load. A service that
        is missing or broken is logged and skipped; the server still starts."""
        return cls(fcm=_fcm_from_settings(settings), apns=_apns_from_settings(settings))


def _fcm_from_settings(settings) -> PushSender | None:
    from .push_fcm import FcmSender

    if settings.firebase_credentials is None:
        logger.warning("FCM not configured (FIREBASE_CREDENTIALS unset): Android phones get no pushes")
        return None
    try:
        return FcmSender.from_service_account(settings.firebase_credentials)
    except Exception as e:
        logger.error("FCM disabled: could not load FIREBASE_CREDENTIALS %s: %s", settings.firebase_credentials, e)
        return None


def _apns_from_settings(settings) -> PushSender | None:
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    from .push_apns import ApnsSender

    names = {
        "APNS_KEY_FILE": settings.apns_key_file,
        "APNS_KEY_ID": settings.apns_key_id,
        "APNS_TEAM_ID": settings.apns_team_id,
        "APNS_BUNDLE_ID": settings.apns_bundle_id,
    }
    missing = [name for name, value in names.items() if not value]
    if missing:
        logger.warning("APNs not configured (%s unset): iPhones get no pushes", ", ".join(missing))
        return None
    try:
        key_pem = settings.apns_key_file.read_text()
        load_pem_private_key(key_pem.encode(), password=None)  # fail now, not on every push
    except Exception as e:
        logger.error("APNs disabled: could not load APNS_KEY_FILE %s: %s", settings.apns_key_file, e)
        return None
    return ApnsSender(key_pem, settings.apns_key_id, settings.apns_team_id, settings.apns_bundle_id)
