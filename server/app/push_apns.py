"""iPhone pushes straight to Apple Push Notification service (HTTP/2, .p8 token auth)."""

import asyncio
import logging
import time
from collections.abc import Sequence

import httpx2
import jwt

from .push import ACTION_CATEGORY, PushNotice, PushResult, PushTarget

logger = logging.getLogger(__name__)

# Development builds register sandbox tokens; preview/production builds register
# production ones. A device that didn't say is treated as production.
APNS_HOSTS = {
    "production": "https://api.push.apple.com",
    "development": "https://api.sandbox.push.apple.com",
}
# Apple accepts a provider token for up to an hour and rejects refreshing it
# more often than every 20 minutes.
TOKEN_LIFETIME_SECONDS = 50 * 60


def apns_payload(notice: PushNotice) -> dict:
    payload = {
        "aps": {"alert": {"title": notice.title, "body": notice.body}, "sound": "default"},
        "message_id": notice.message_id,
    }
    if notice.actionable:
        # The app registered Accept and Decline buttons under this category id.
        payload["aps"]["category"] = ACTION_CATEGORY
    if notice.images:
        # iOS only shows a banner picture through a Notification Service Extension in
        # the app, which downloads `image_url` when mutable-content is set. Without that
        # extension iOS ignores both, so this is safe to send before the extension exists.
        payload["aps"]["mutable-content"] = 1
        payload["image_url"] = notice.image_url
        payload["images"] = notice.images
    return payload


class ApnsSender:
    def __init__(
        self,
        key_pem: str,
        key_id: str,
        team_id: str,
        bundle_id: str,
        *,
        client: httpx2.AsyncClient | None = None,
        timeout_seconds: float = 10,
    ) -> None:
        self._key_pem = key_pem
        self._key_id = key_id
        self._team_id = team_id
        self._bundle_id = bundle_id
        self._client = client or httpx2.AsyncClient(http2=True, timeout=timeout_seconds)
        self._token: str | None = None
        self._token_issued_at = 0.0

    def auth_token(self) -> str:
        """The signed provider token, reused until TOKEN_LIFETIME_SECONDS have passed."""
        now = time.time()
        if self._token is None or now - self._token_issued_at >= TOKEN_LIFETIME_SECONDS:
            self._token = jwt.encode(
                {"iss": self._team_id, "iat": int(now)},
                self._key_pem,
                algorithm="ES256",
                headers={"kid": self._key_id},
            )
            self._token_issued_at = now
        return self._token

    async def send(self, notice: PushNotice, targets: Sequence[PushTarget]) -> list[PushResult]:
        return list(await asyncio.gather(*(self._send_one(notice, t) for t in targets)))

    async def _send_one(self, notice: PushNotice, target: PushTarget) -> PushResult:
        host = APNS_HOSTS[target.apns_environment or "production"]
        try:
            response = await self._client.post(
                f"{host}/3/device/{target.token}",
                json=apns_payload(notice),
                headers={
                    "authorization": f"bearer {self.auth_token()}",
                    "apns-topic": self._bundle_id,
                    "apns-push-type": "alert",
                    "apns-priority": "10",
                    "apns-collapse-id": notice.message_id,
                },
            )
        except httpx2.HTTPError as e:
            logger.warning("APNs push to device %s failed: %r", target.device_id, e)
            return PushResult.FAILED

        if response.status_code == 200:
            return PushResult.ACCEPTED
        logger.warning("APNs push to device %s: HTTP %s %s", target.device_id, response.status_code, _reason(response))
        return PushResult.TOKEN_DEAD if response.status_code == 410 else PushResult.FAILED

    async def aclose(self) -> None:
        await self._client.aclose()


def _reason(response: httpx2.Response) -> str:
    try:
        return response.json().get("reason", "")
    except ValueError:
        return response.text[:200]
