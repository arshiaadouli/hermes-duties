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
    if len(text.encode("utf-8")) <= max_bytes:
        return text
    budget = max_bytes - len(ELLIPSIS.encode("utf-8"))
    # Dropping a partial trailing character keeps the result valid text.
    kept = text.encode("utf-8")[:budget].decode("utf-8", errors="ignore")
    return kept + ELLIPSIS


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
        positions: dict[Platform, list[int]] = {}
        for i, target in enumerate(targets):
            if self._senders.get(target.platform) is not None:
                positions.setdefault(target.platform, []).append(i)

        platforms = list(positions)
        outcomes = await asyncio.gather(
            *(
                self._senders[p].send(notice, [targets[i] for i in positions[p]])
                for p in platforms
            ),
            return_exceptions=True,
        )
        for platform, outcome in zip(platforms, outcomes):
            indexes = positions[platform]
            if isinstance(outcome, BaseException):
                logger.error(
                    "Push to %d %s device(s) failed",
                    len(indexes),
                    platform,
                    exc_info=outcome,
                )
                outcome = [PushResult.FAILED] * len(indexes)
            for i, result in zip(indexes, outcome):
                results[i] = result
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
