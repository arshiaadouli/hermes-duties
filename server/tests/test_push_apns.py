import asyncio
import json

import httpx2
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from app import push_apns
from app.push import ACTION_CATEGORY, PushNotice, PushResult, PushTarget
from app.push_apns import TOKEN_LIFETIME_SECONDS, ApnsSender, apns_payload

NOTICE = PushNotice("665f0c0e9b1e8a1d2c3b4a59", "Hello", "World")
KEY_ID = "KEYID12345"
TEAM_ID = "TEAMID1234"
BUNDLE_ID = "com.fuelzone.messagelistener"


def ios_target(token: str = "abc", env: str | None = None) -> PushTarget:
    return PushTarget(device_id="device-ios-1", platform="ios", token=token, apns_environment=env)


@pytest.fixture(scope="module")
def key() -> tuple[str, bytes]:
    """A throwaway P-256 key, as Apple's .p8 files are: (private PEM, public PEM)."""
    private = ec.generate_private_key(ec.SECP256R1())
    private_pem = private.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    public_pem = private.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return private_pem, public_pem


def make_sender(key, handler) -> tuple[ApnsSender, list[httpx2.Request]]:
    captured: list[httpx2.Request] = []

    def record(request: httpx2.Request) -> httpx2.Response:
        captured.append(request)
        return handler(request)

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(record))
    sender = ApnsSender(key[0], KEY_ID, TEAM_ID, BUNDLE_ID, client=client)
    return sender, captured


def ok(request: httpx2.Request) -> httpx2.Response:
    return httpx2.Response(200)


def test_apns_payload():
    assert apns_payload(NOTICE) == {
        "aps": {"alert": {"title": "Hello", "body": "World"}, "sound": "default"},
        "message_id": NOTICE.message_id,
    }


def test_posts_alert_to_production_when_environment_unknown(key):
    sender, captured = make_sender(key, ok)
    results = asyncio.run(sender.send(NOTICE, [ios_target(token="abc", env=None)]))

    assert results == [PushResult.ACCEPTED]
    req = captured[0]
    assert req.method == "POST"
    assert str(req.url) == "https://api.push.apple.com/3/device/abc"
    assert req.headers["apns-topic"] == BUNDLE_ID
    assert req.headers["apns-push-type"] == "alert"
    assert req.headers["apns-priority"] == "10"
    assert req.headers["apns-collapse-id"] == NOTICE.message_id
    assert json.loads(req.content) == apns_payload(NOTICE)

    token = req.headers["authorization"].removeprefix("bearer ")
    assert jwt.get_unverified_header(token)["kid"] == KEY_ID
    claims = jwt.decode(token, key[1], algorithms=["ES256"])
    assert claims["iss"] == TEAM_ID
    assert isinstance(claims["iat"], int)


def test_production_tokens_go_to_production(key):
    sender, captured = make_sender(key, ok)
    asyncio.run(sender.send(NOTICE, [ios_target(env="production")]))
    assert captured[0].url.host == "api.push.apple.com"


def test_development_tokens_go_to_sandbox(key):
    sender, captured = make_sender(key, ok)
    asyncio.run(sender.send(NOTICE, [ios_target(env="development")]))
    assert captured[0].url.host == "api.sandbox.push.apple.com"


def test_sends_to_every_target_in_order(key):
    def by_token(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(410 if request.url.path.endswith("/gone") else 200)

    sender, captured = make_sender(key, by_token)
    results = asyncio.run(sender.send(NOTICE, [ios_target("one"), ios_target("gone"), ios_target("two")]))
    assert results == [PushResult.ACCEPTED, PushResult.TOKEN_DEAD, PushResult.ACCEPTED]
    assert sorted(r.url.path for r in captured) == ["/3/device/gone", "/3/device/one", "/3/device/two"]


@pytest.mark.parametrize(
    "status, body, expected",
    [
        (200, b"", PushResult.ACCEPTED),
        (410, b'{"reason":"Unregistered"}', PushResult.TOKEN_DEAD),
        (400, b'{"reason":"BadDeviceToken"}', PushResult.FAILED),
        (403, b'{"reason":"InvalidProviderToken"}', PushResult.FAILED),
        (500, b"not json", PushResult.FAILED),
    ],
)
def test_status_mapping(key, status, body, expected):
    sender, _ = make_sender(key, lambda request: httpx2.Response(status, content=body))
    assert asyncio.run(sender.send(NOTICE, [ios_target()])) == [expected]


def test_transport_error_is_failed(key):
    def boom(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("no route to host", request=request)

    sender, _ = make_sender(key, boom)
    assert asyncio.run(sender.send(NOTICE, [ios_target()])) == [PushResult.FAILED]


def test_auth_token_is_reused_then_renewed(key, monkeypatch):
    now = [1_800_000_000.0]
    monkeypatch.setattr(push_apns.time, "time", lambda: now[0])
    sender, _ = make_sender(key, ok)

    first = sender.auth_token()
    now[0] += 60
    assert sender.auth_token() == first
    now[0] += TOKEN_LIFETIME_SECONDS
    renewed = sender.auth_token()
    assert renewed != first
    # The fake clock runs ahead of the real one, so skip PyJWT's own iat check.
    claims = jwt.decode(renewed, key[1], algorithms=["ES256"], options={"verify_iat": False})
    assert claims["iat"] == int(now[0])


def test_aclose_closes_its_client(key):
    sender, _ = make_sender(key, ok)
    asyncio.run(sender.aclose())
    assert sender._client.is_closed


def test_apns_payload_without_pictures_is_plain():
    payload = apns_payload(NOTICE)
    assert "mutable-content" not in payload["aps"]
    assert "image_url" not in payload and "images" not in payload


def test_actionable_apns_payload_names_the_button_category():
    payload = apns_payload(PushNotice(NOTICE.message_id, "Hello", "World", category=ACTION_CATEGORY))
    assert payload["aps"]["alert"] == {"title": "Hello", "body": "World"}  # same title and text
    assert payload["aps"]["category"] == ACTION_CATEGORY


def test_plain_apns_payload_has_no_category():
    assert "category" not in apns_payload(NOTICE)["aps"]


def test_apns_payload_with_pictures_asks_for_the_service_extension():
    links = {
        "banner": "http://100.108.33.91:8002/media/665f0c0e9b1e8a1d2c3b4a59/banner.jpg?sig=aa",
        "detail": "http://100.108.33.91:8002/media/665f0c0e9b1e8a1d2c3b4a59/detail.jpg?sig=bb",
    }
    payload = apns_payload(PushNotice(NOTICE.message_id, "Hello", "World", links))
    assert payload["aps"]["mutable-content"] == 1
    assert payload["aps"]["alert"] == {"title": "Hello", "body": "World"}
    assert payload["image_url"] == links["banner"] and payload["images"] == links
    assert len(json.dumps(payload).encode()) < 4096  # APNs' payload limit
