import asyncio
import json
import threading
import time
import warnings
from types import SimpleNamespace

import pytest
import firebase_admin
from firebase_admin import exceptions, messaging

from app import push_fcm
from app.push import ACTION_CATEGORY, PushNotice, PushResult, PushTarget
from app.push_fcm import FcmSender, fcm_message, fcm_result

MESSAGE_ID = "665f0c0e9b1e8a1d2c3b4a59"
NOTICE = PushNotice(MESSAGE_ID, "Hi", "There")


def android_target(i: int) -> PushTarget:
    return PushTarget(device_id=f"device-{i:04d}", platform="android", token=f"tok-{i}")


def test_fcm_message_fields():
    m = fcm_message(NOTICE, "tok")
    assert m.token == "tok"
    assert (m.notification.title, m.notification.body) == ("Hi", "There")
    assert m.android.priority == "high"
    assert m.android.notification.channel_id == "messages"
    assert m.android.notification.tag == MESSAGE_ID
    assert m.data == {"message_id": MESSAGE_ID}


def test_fcm_message_without_pictures_has_no_image():
    m = fcm_message(NOTICE, "tok")
    assert m.android.notification.image is None
    assert "images" not in m.data


def test_fcm_message_carries_the_banner_picture_and_all_links():
    links = {
        "banner": "http://100.108.33.91:8002/media/665f0c0e9b1e8a1d2c3b4a59/banner.jpg?sig=aa",
        "detail": "http://100.108.33.91:8002/media/665f0c0e9b1e8a1d2c3b4a59/detail.jpg?sig=bb",
        "plate": "http://100.108.33.91:8002/media/665f0c0e9b1e8a1d2c3b4a59/plate.jpg?sig=cc",
    }
    m = fcm_message(PushNotice(MESSAGE_ID, "Hi", "There", links), "tok")
    assert m.android.notification.image == links["banner"]
    assert m.data["message_id"] == MESSAGE_ID
    assert json.loads(m.data["images"]) == links
    assert all(isinstance(v, str) for v in m.data.values())  # FCM data values must be strings
    assert sum(len(k) + len(v) for k, v in m.data.items()) < 1000  # far below FCM's 4096-byte limit


def test_actionable_fcm_message_is_data_only_with_the_same_title_and_text():
    # Buttons can only be added by the app (expo-notifications), which builds the banner
    # from a data-only message; an FCM `notification` block would be drawn without them.
    m = fcm_message(PushNotice(MESSAGE_ID, "Hi", "There", category=ACTION_CATEGORY), "tok")
    assert m.token == "tok"
    assert m.notification is None
    assert m.android.priority == "high"
    assert m.data == {
        "message_id": MESSAGE_ID,
        "title": "Hi",
        "message": "There",
        "categoryId": ACTION_CATEGORY,
        "channelId": "messages",
        "tag": MESSAGE_ID,
    }
    assert all(isinstance(v, str) for v in m.data.values())


def test_actionable_fcm_message_still_carries_the_picture_links():
    links = {"banner": "http://h/media/x/banner.jpg?sig=aa"}
    m = fcm_message(PushNotice(MESSAGE_ID, "Hi", "There", links, category=ACTION_CATEGORY), "tok")
    assert json.loads(m.data["images"]) == links
    assert m.android.notification is None  # data-only: FCM can't show the picture


def test_plain_fcm_message_has_no_buttons():
    m = fcm_message(NOTICE, "tok")
    assert "categoryId" not in m.data
    assert m.notification is not None


def test_fcm_message_does_not_leak_the_token_deprecation_warning():
    # expo-notifications gives an FCM registration token, not an installation ID (fid),
    # so `token` is the right field even though firebase-admin marks it deprecated.
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert fcm_message(NOTICE, "tok").token == "tok"


@pytest.mark.parametrize(
    "exc, expected",
    [
        (None, PushResult.ACCEPTED),
        (messaging.UnregisteredError("gone"), PushResult.TOKEN_DEAD),
        (messaging.SenderIdMismatchError("wrong project"), PushResult.FAILED),
        (exceptions.InvalidArgumentError("bad"), PushResult.FAILED),
        (exceptions.UnavailableError("try later"), PushResult.FAILED),
    ],
)
def test_fcm_result(exc, expected):
    assert fcm_result(SimpleNamespace(success=exc is None, exception=exc)) == expected


def test_send_batches_by_500_and_keeps_order(monkeypatch):
    sent_tokens: list[list[str]] = []

    async def fake_send_each_async(messages, dry_run=False, app=None):
        sent_tokens.append([m.token for m in messages])
        return SimpleNamespace(
            responses=[
                SimpleNamespace(
                    success=m.token != "tok-500",
                    exception=None if m.token != "tok-500" else messaging.UnregisteredError("gone"),
                )
                for m in messages
            ]
        )

    monkeypatch.setattr(push_fcm.messaging, "send_each_async", fake_send_each_async)
    targets = [android_target(i) for i in range(501)]
    results = asyncio.run(FcmSender(app=object()).send(NOTICE, targets))

    assert [len(batch) for batch in sent_tokens] == [500, 1]
    assert sum(sent_tokens, []) == [t.token for t in targets]
    assert results == [PushResult.ACCEPTED] * 500 + [PushResult.TOKEN_DEAD]


def test_send_passes_its_firebase_app(monkeypatch):
    apps = []

    async def fake_send_each_async(messages, dry_run=False, app=None):
        apps.append(app)
        return SimpleNamespace(responses=[SimpleNamespace(success=True, exception=None)])

    monkeypatch.setattr(push_fcm.messaging, "send_each_async", fake_send_each_async)
    firebase_app = object()
    asyncio.run(FcmSender(app=firebase_app).send(NOTICE, [android_target(0)]))
    assert apps == [firebase_app]


def write_service_account(path):
    """A throwaway service-account file: a real RSA key, but no real project."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    path.write_text(
        json.dumps(
            {
                "type": "service_account",
                "project_id": "test-project",
                "private_key_id": "0" * 40,
                "private_key": pem,
                "client_email": "push@test-project.iam.gserviceaccount.com",
                "client_id": "1",
                "token_uri": "https://oauth2.googleapis.com/token",
            }
        )
    )
    return path


def test_aclose_works_after_a_send_inside_a_running_loop(tmp_path):
    # firebase-admin creates its messaging service on the first send; deleting the
    # app afterwards must not break server shutdown, which runs inside the event loop.
    sender = FcmSender.from_service_account(write_service_account(tmp_path / "sa.json"))
    try:
        messaging._get_messaging_service(sender._app)  # what the first send does

        async def shutdown():
            await sender.aclose()

        asyncio.run(shutdown())
        with pytest.raises(ValueError):
            firebase_admin.get_app("messagelistener-fcm")  # gone, so a restart can initialize again
    finally:
        try:
            firebase_admin.delete_app(firebase_admin.get_app("messagelistener-fcm"))
        except ValueError:
            pass


def fake_firebase_app(valid: bool, on_refresh=None):
    """Just enough of a firebase_admin.App for FcmSender: a credential that can refresh."""
    google_credential = SimpleNamespace(valid=valid, refresh_threads=[])

    def refresh(request):
        google_credential.refresh_threads.append(threading.get_ident())
        if on_refresh is not None:
            on_refresh()
        google_credential.valid = True

    google_credential.refresh = refresh
    return SimpleNamespace(credential=SimpleNamespace(get_credential=lambda: google_credential)), google_credential


def record_send_threads(monkeypatch, google_credential):
    send_threads = []

    async def fake_send_each_async(messages, dry_run=False, app=None):
        send_threads.append(threading.get_ident())
        assert google_credential.valid, "sent before the credential was refreshed"
        return SimpleNamespace(responses=[SimpleNamespace(success=True, exception=None)] * len(messages))

    monkeypatch.setattr(push_fcm.messaging, "send_each_async", fake_send_each_async)
    return send_threads


def test_send_refreshes_an_expired_credential_off_the_event_loop(monkeypatch):
    # firebase-admin would otherwise refresh it synchronously, freezing the server.
    app, google_credential = fake_firebase_app(valid=False)
    send_threads = record_send_threads(monkeypatch, google_credential)

    results = asyncio.run(FcmSender(app=app).send(NOTICE, [android_target(0)]))

    assert results == [PushResult.ACCEPTED]
    assert len(google_credential.refresh_threads) == 1
    assert google_credential.refresh_threads[0] != send_threads[0]


def test_send_leaves_a_valid_credential_alone(monkeypatch):
    app, google_credential = fake_firebase_app(valid=True)
    record_send_threads(monkeypatch, google_credential)
    asyncio.run(FcmSender(app=app).send(NOTICE, [android_target(0)]))
    assert google_credential.refresh_threads == []


def test_send_gives_up_when_the_credential_refresh_hangs(monkeypatch):
    app, google_credential = fake_firebase_app(valid=False, on_refresh=lambda: time.sleep(1))
    send_threads = record_send_threads(monkeypatch, google_credential)

    with pytest.raises(TimeoutError):
        asyncio.run(FcmSender(app=app, timeout_seconds=0.1).send(NOTICE, [android_target(0)]))
    assert send_threads == []
