import asyncio

import pytest

from app.push import PushNotice, PushResult, Pusher, PushTarget, shorten_for_banner

NOTICE = PushNotice(message_id="665f0c0e9b1e8a1d2c3b4a59", title="Hello", body="World")

IOS1 = PushTarget(device_id="device-ios-1", platform="ios", token="i1")
ANDROID1 = PushTarget(device_id="device-and-1", platform="android", token="a1")
IOS2 = PushTarget(device_id="device-ios-2", platform="ios", token="i2", apns_environment="development")


class RecordingSender:
    """Records each call; returns ACCEPTED for every target, or raises when told to."""

    def __init__(self) -> None:
        self.calls: list[tuple[PushNotice, list[PushTarget]]] = []
        self.raise_with: Exception | None = None

    async def send(self, notice, targets):
        self.calls.append((notice, list(targets)))
        if self.raise_with is not None:
            raise self.raise_with
        return [PushResult.ACCEPTED for _ in targets]

    async def aclose(self) -> None:
        pass


@pytest.fixture
def android_sender() -> RecordingSender:
    return RecordingSender()


@pytest.fixture
def ios_sender() -> RecordingSender:
    return RecordingSender()


def test_routes_by_platform_and_keeps_order(android_sender, ios_sender):
    results = asyncio.run(Pusher(fcm=android_sender, apns=ios_sender).send(NOTICE, [IOS1, ANDROID1, IOS2]))
    assert results == [PushResult.ACCEPTED] * 3
    assert len(android_sender.calls) == 1 and len(ios_sender.calls) == 1
    assert android_sender.calls[0][0] == NOTICE
    assert [t.token for t in android_sender.calls[0][1]] == ["a1"]
    assert [t.token for t in ios_sender.calls[0][1]] == ["i1", "i2"]


def test_results_follow_target_order_when_platforms_answer_differently(android_sender, ios_sender):
    async def dead(notice, targets):
        return [PushResult.TOKEN_DEAD for _ in targets]

    ios_sender.send = dead
    results = asyncio.run(Pusher(fcm=android_sender, apns=ios_sender).send(NOTICE, [IOS1, ANDROID1, IOS2]))
    assert results == [PushResult.TOKEN_DEAD, PushResult.ACCEPTED, PushResult.TOKEN_DEAD]


def test_missing_sender_skips_its_platform(android_sender):
    results = asyncio.run(Pusher(fcm=android_sender).send(NOTICE, [IOS1, ANDROID1]))
    assert results == [PushResult.SKIPPED, PushResult.ACCEPTED]


def test_sender_exception_fails_only_its_platform(android_sender, ios_sender):
    ios_sender.raise_with = RuntimeError("network down")
    results = asyncio.run(Pusher(fcm=android_sender, apns=ios_sender).send(NOTICE, [IOS1, ANDROID1]))
    assert results == [PushResult.FAILED, PushResult.ACCEPTED]


def test_no_targets_sends_nothing(android_sender, ios_sender):
    assert asyncio.run(Pusher(fcm=android_sender, apns=ios_sender).send(NOTICE, [])) == []
    assert android_sender.calls == [] and ios_sender.calls == []


def test_enabled_flags(android_sender, ios_sender):
    assert (Pusher(fcm=android_sender).fcm_enabled, Pusher(fcm=android_sender).apns_enabled) == (True, False)
    assert (Pusher(apns=ios_sender).fcm_enabled, Pusher(apns=ios_sender).apns_enabled) == (False, True)
    assert (Pusher().fcm_enabled, Pusher().apns_enabled) == (False, False)


def test_aclose_closes_every_sender(android_sender, ios_sender):
    closed = []

    async def close_fcm():
        closed.append("android_sender")

    async def close_apns():
        closed.append("ios_sender")

    android_sender.aclose, ios_sender.aclose = close_fcm, close_apns
    asyncio.run(Pusher(fcm=android_sender, apns=ios_sender).aclose())
    assert sorted(closed) == ["android_sender", "ios_sender"]


def test_shorten_for_banner_keeps_short_text():
    assert shorten_for_banner("hello") == "hello"
    assert shorten_for_banner("") == ""


def test_shorten_for_banner_keeps_text_exactly_at_the_limit():
    assert shorten_for_banner("x" * 1000) == "x" * 1000


def test_shorten_for_banner_cuts_long_text():
    out = shorten_for_banner("x" * 4000)
    assert len(out.encode("utf-8")) <= 1000
    assert out.endswith("…")
    assert out.startswith("x" * 900)


def test_shorten_for_banner_never_splits_a_character():
    original = "é🙂" * 1000
    out = shorten_for_banner(original)
    encoded = out.encode("utf-8")  # raises if a character was broken
    assert len(encoded) <= 1000
    assert out.endswith("…")
    assert original.startswith(out[:-1])


def test_aclose_closes_the_other_sender_when_one_fails(android_sender, ios_sender):
    closed = []

    async def broken():
        raise RuntimeError("cleanup failed")

    async def close_ios():
        closed.append("ios_sender")

    android_sender.aclose, ios_sender.aclose = broken, close_ios
    asyncio.run(Pusher(fcm=android_sender, apns=ios_sender).aclose())  # must not raise
    assert closed == ["ios_sender"]
