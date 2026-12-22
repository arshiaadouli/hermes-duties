import asyncio
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

import app.config
from app.config import Settings
from app.push import ACTION_CATEGORY, PushResult, Pusher

from .conftest import register
from .test_api import ids, new_device, send

A = "device-aaaa-0001"
B = "device-bbbb-0002"
C = "device-cccc-0003"


def can_push(client):
    return {d["id"]: d["can_push"] for d in client.get("/devices").json()}


def test_broadcast_pushes_to_every_device_with_a_token(client, fcm, apns):
    register(client, A, push_token="ta")
    register(client, B, platform="ios", push_token="tb", apns_environment="development")
    register(client, C, push_token=None)

    sent = send(client, "Hello", "World").json()

    assert sent["delivered"] == 2
    notice, targets = fcm.calls[0]
    assert (notice.message_id, notice.title, notice.body) == (sent["id"], "Hello", "World")
    assert [(t.device_id, t.token) for t in targets] == [(A, "ta")]
    [(apns_notice, apns_targets)] = apns.calls
    assert apns_notice == notice
    assert [(t.device_id, t.token, t.apns_environment) for t in apns_targets] == [(B, "tb", "development")]


def test_actionable_flag_reaches_the_push_of_both_platforms(client, fcm, apns):
    register(client, A, push_token="ta")
    register(client, B, platform="ios", push_token="tb")

    sent = client.post("/messages", json={"title": "Hello", "body": "World", "actionable": True}).json()

    assert sent["delivered"] == 2
    assert fcm.calls[0][0].category == apns.calls[0][0].category == ACTION_CATEGORY
    assert (fcm.calls[0][0].title, fcm.calls[0][0].body) == ("Hello", "World")


def test_a_plain_message_is_not_actionable(client, fcm):
    register(client, A, push_token="ta")
    send(client, "Hello", "World")
    assert fcm.calls[0][0].category is None


def test_actionable_message_about_a_notification_names_its_type_as_the_button_category(client, fcm):
    register(client, A, push_token="ta")
    # A notification has to belong to an application, so that is made first.
    application_id = client.post("/applications", json={"name": "Depot", "slug": "depot"}).json()["id"]
    gate = {"name": "ANPR Gated", "slug": "anpr-gated", "application_id": application_id}
    notification_id = client.post("/notifications", json=gate).json()["id"]
    a_user_of(client, notification_id, A)
    client.post("/messages", json={"title": "Hello", "notification_id": notification_id, "actionable": True})
    client.post("/messages", json={"title": "Hello", "notification_id": notification_id})  # not actionable
    # A sender that still uses the old name gets the notification's buttons too, not the general ones.
    client.post("/messages", json={"title": "Hello", "application_id": notification_id, "actionable": True})
    # The notification's slug, not its application's, with "_" for the "-" a category id can't have.
    assert [notice.category for notice, _ in fcm.calls] == ["anpr_gated", None, "anpr_gated"]


def a_user_of(client, notification_id, *device_ids, username="sam", **fields):
    """Makes a user with a notification_users record for the notification, signed in on the (Android)
    devices. Answers the user's id."""
    user_id = client.post("/users", json={"username": username, **fields}).json()["id"]
    client.post("/notification_users", json={"notification_id": notification_id, "user_id": user_id})
    for device_id in device_ids:
        register(client, device_id, user_id=user_id)
    return user_id


def tank_and_gate(client):
    """Two notifications, by id."""
    application_id = client.post("/applications", json={"name": "Depot", "slug": "depot"}).json()["id"]
    return [
        client.post("/notifications", json={"name": name, "slug": name, "application_id": application_id}).json()["id"]
        for name in ("tank", "gate")
    ]


def test_message_about_a_notification_pushes_only_to_the_phones_of_its_users(client, fcm, apns):
    register(client, A, push_token="ta")
    register(client, B, push_token="tb")  # its user has a record for another notification only
    register(client, C, platform="ios", push_token="tc")  # nobody is signed in on it
    tank, gate = tank_and_gate(client)
    sam = a_user_of(client, tank, A)
    # A group that lists the notification does not make its users get the push.
    yard = client.post("/groups", json={"name": "Yard", "slug": "yard", "notification_ids": [tank]}).json()["id"]
    kim = a_user_of(client, gate, B, username="kim", group_ids=[yard])

    def delivered(**fields):
        return client.post("/messages", json={"title": "Low", "notification_id": tank, **fields}).json()["delivered"]

    assert delivered() == 1
    assert [t.token for t in fcm.calls[0][1]] == ["ta"]
    assert apns.calls == []
    # Naming a device does not get round that.
    assert (delivered(device_id=B), delivered(device_id=A)) == (0, 1)
    # A registration that leaves user_id out keeps who is signed in; null signs them out.
    register(client, A)
    assert delivered() == 1
    register(client, A, user_id=None)
    assert delivered() == 0
    register(client, A, user_id=sam)
    # Every user with a record gets it, on every phone, whatever the record's operations (sam's has none).
    kims = client.post("/notification_users", json={"notification_id": tank, "user_id": kim, "operations": ["write"]}).json()
    assert delivered() == 2
    register(client, C, platform="ios", user_id=sam)
    assert delivered() == 3
    # Without the record, no push.
    client.delete(f"/notification_users/{kims['id']}")
    assert delivered() == 2
    # A message about no notification still goes to every device.
    assert send(client).json()["delivered"] == 3


def test_list_and_search_for_a_user_have_only_the_messages_of_their_notifications(client):
    tank, gate = tank_and_gate(client)
    # In a group that lists the other notification: that does not count.
    yard = client.post("/groups", json={"name": "Yard", "slug": "yard", "notification_ids": [gate]}).json()["id"]
    sam = a_user_of(client, tank, group_ids=[yard])
    about_tank = client.post("/messages", json={"title": "tank low", "notification_id": tank}).json()["id"]
    client.post("/messages", json={"title": "tank gate open", "notification_id": gate})
    about_none = send(client, "tank news").json()["id"]

    def listed(**params):
        return ids(client.get("/messages", params=params).json())

    def found(**fields):
        return ids(client.post("/messages/keyword", json={"value": "tank", **fields}).json())

    assert listed(user_id=sam) == found(user_id=sam) == [about_none, about_tank]
    assert len(listed()) == len(found()) == 3  # no user: every message
    # A user who is gone has only the messages about no notification.
    assert listed(user_id="0" * 24) == found(user_id="0" * 24) == [about_none]
    assert client.get("/messages", params={"user_id": "sam"}).status_code == 422


def test_targeted_send_pushes_only_to_that_device(client, fcm, apns):
    register(client, A, push_token="ta")
    register(client, B, push_token="tb")
    register(client, C, platform="ios", push_token="tc")

    sent = send(client, "Just you", device_id=B).json()

    assert sent["delivered"] == 1
    assert [t.token for t in fcm.calls[0][1]] == ["tb"]
    assert apns.calls == []


def test_targeted_send_to_device_without_token_delivers_zero(client, fcm, apns):
    register(client, A, push_token=None)
    assert send(client, device_id=A).json()["delivered"] == 0
    assert send(client, device_id=new_device()).json()["delivered"] == 0
    assert fcm.calls == [] and apns.calls == []


def test_broadcast_with_no_devices_delivers_zero(client, fcm):
    r = send(client)
    assert r.status_code == 201 and r.json()["delivered"] == 0
    assert fcm.calls == []


def test_dead_token_is_forgotten_other_failures_are_kept(client, fcm):
    register(client, A, push_token="dead")
    register(client, B, push_token="flaky")
    register(client, C, push_token="fine")
    fcm.results_by_token = {"dead": PushResult.TOKEN_DEAD, "flaky": PushResult.FAILED}

    assert send(client).json()["delivered"] == 1
    assert can_push(client) == {A: False, B: True, C: True}


def test_dead_token_cleanup_spares_a_token_replaced_mid_send(client, fcm, raw_db):
    register(client, A, push_token="old")
    fcm.results_by_token = {"old": PushResult.TOKEN_DEAD}
    # The phone registers a new token while the push to its old one is in flight.
    fcm.during_send = lambda: raw_db.devices.update_one({"_id": A}, {"$set": {"push_token": "new"}})

    send(client)

    assert raw_db.devices.find_one({"_id": A})["push_token"] == "new"


def test_message_is_saved_even_when_every_push_fails(client, fcm):
    register(client, A, push_token="t")
    fcm.results_by_token = {"t": PushResult.FAILED}

    r = send(client, "kept")

    assert r.status_code == 201 and r.json()["delivered"] == 0
    assert client.get("/messages").json()[0]["title"] == "kept"


def test_long_body_is_shortened_in_push_but_not_in_history(client, fcm):
    register(client, A, push_token="t")

    send(client, body="é" * 4000)

    pushed = fcm.calls[0][0].body
    assert len(pushed.encode("utf-8")) <= 1000 and pushed.endswith("…")
    assert client.get("/messages").json()[0]["body"] == "é" * 4000


def test_short_body_is_the_banner_text_and_the_list_preview(client, fcm):
    register(client, A, push_token="t")

    sent = client.post("/messages", json={"title": "Hello", "body": "x" * 200, "short_body": "Short"}).json()
    assert (fcm.calls[0][0].body, sent["short_body"], sent["body"]) == ("Short", "Short", "x" * 200)

    # Without one, the banner gets the whole body and the list its first 50 characters.
    sent = send(client, body="y" * 200).json()
    assert (fcm.calls[1][0].body, sent["short_body"]) == ("y" * 200, "y" * 50)


def test_changing_or_deleting_a_message_pushes_nothing(client, fcm, apns):
    register(client, A, push_token="ta")
    register(client, B, platform="ios", push_token="tb")
    sent = send(client, "Hello", "World").json()
    assert (sent["delivered"], len(fcm.calls), len(apns.calls)) == (2, 1, 1)

    changes = {"title": "Changed", "body": "New text", "short_body": "New"}
    assert client.put(f"/messages/{sent['id']}", json=changes).status_code == 200
    assert client.delete(f"/messages/{sent['id']}").status_code == 204
    # The phones are told of neither: a banner one already shows stays as it was sent.
    assert (len(fcm.calls), len(apns.calls)) == (1, 1)


def test_health_reports_push_services(client):
    assert client.get("/health").json() == {"status": "ok", "fcm": True, "apns": True}


def test_unconfigured_server_still_saves_and_reports(unconfigured_client):
    register(unconfigured_client, A, push_token="t")
    register(unconfigured_client, B, platform="ios", push_token="i")

    r = send(unconfigured_client, "still saved")

    assert r.status_code == 201 and r.json()["delivered"] == 0
    assert unconfigured_client.get("/messages").json()[0]["title"] == "still saved"
    assert can_push(unconfigured_client) == {A: True, B: True}  # skipped, not forgotten
    assert unconfigured_client.get("/health").json() == {"status": "ok", "fcm": False, "apns": False}


def test_from_settings_without_credentials_has_no_senders(test_settings):
    p = Pusher.from_settings(test_settings)
    assert (p.fcm_enabled, p.apns_enabled) == (False, False)


def test_from_settings_survives_a_missing_credential_file(test_settings, tmp_path):
    p = Pusher.from_settings(
        test_settings.model_copy(
            update={
                "firebase_credentials": tmp_path / "missing.json",
                "apns_key_file": tmp_path / "missing.p8",
                "apns_key_id": "KEYID12345",
                "apns_team_id": "TEAMID1234",
                "apns_bundle_id": "com.fuelzone.messagelistener",
            }
        )
    )
    assert (p.fcm_enabled, p.apns_enabled) == (False, False)


def test_from_settings_needs_every_apns_setting(test_settings, tmp_path):
    key_file = write_p8(tmp_path / "AuthKey.p8")
    p = Pusher.from_settings(test_settings.model_copy(update={"apns_key_file": key_file, "apns_key_id": "K"}))
    assert p.apns_enabled is False


def write_p8(path):
    """Write a real P-256 key, the kind Apple's .p8 files hold."""
    key = ec.generate_private_key(ec.SECP256R1())
    path.write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    return path


APNS_SETTINGS = {"apns_key_id": "KEYID12345", "apns_team_id": "TEAMID1234", "apns_bundle_id": "com.fuelzone.messagelistener"}


def test_from_settings_builds_apns_sender_from_a_key_file(test_settings, tmp_path):
    key_file = write_p8(tmp_path / "AuthKey.p8")
    p = Pusher.from_settings(test_settings.model_copy(update={"apns_key_file": key_file, **APNS_SETTINGS}))
    try:
        assert (p.fcm_enabled, p.apns_enabled) == (False, True)
    finally:
        asyncio.run(p.aclose())


def test_from_settings_skips_a_key_file_that_is_not_a_key(test_settings, tmp_path):
    key_file = tmp_path / "AuthKey.p8"
    key_file.write_text("-----BEGIN PRIVATE KEY-----\nnot really\n-----END PRIVATE KEY-----\n")
    p = Pusher.from_settings(test_settings.model_copy(update={"apns_key_file": key_file, **APNS_SETTINGS}))
    assert p.apns_enabled is False


def test_from_settings_skips_firebase_credentials_that_are_not_a_service_account(test_settings, tmp_path):
    bad = tmp_path / "firebase.json"
    bad.write_text('{"type": "not_a_service_account"}')
    p = Pusher.from_settings(test_settings.model_copy(update={"firebase_credentials": bad}))
    assert p.fcm_enabled is False


def test_relative_credential_paths_are_read_from_the_server_folder(test_settings):
    settings = Settings(
        db_uri=test_settings.db_uri,
        db_name=test_settings.db_name,
        firebase_credentials="secrets/firebase-service-account.json",
        apns_key_file="secrets/AuthKey.p8",
    )
    server_dir = Path(app.config.__file__).resolve().parent.parent
    assert settings.firebase_credentials == server_dir / "secrets" / "firebase-service-account.json"
    assert settings.apns_key_file == server_dir / "secrets" / "AuthKey.p8"


def test_empty_credential_settings_mean_not_configured(test_settings, monkeypatch):
    # .env.example says "leave empty to skip"; an empty value must not become the server folder.
    monkeypatch.setenv("FIREBASE_CREDENTIALS", "")
    monkeypatch.setenv("APNS_KEY_FILE", "")
    settings = Settings(_env_file=None, db_uri=test_settings.db_uri, db_name=test_settings.db_name)
    # Compare plain values, so a failure never prints the settings (and the database URI).
    firebase_credentials, apns_key_file = settings.firebase_credentials, settings.apns_key_file
    assert firebase_credentials is None
    assert apns_key_file is None


def test_a_slug_typed_in_as_a_number_still_names_the_button_category(client, fcm, raw_db):
    register(client, A, push_token="ta")
    notification_id = str(raw_db.notifications.insert_one({"name": "Gate", "slug": 12}).inserted_id)  # by hand
    a_user_of(client, notification_id, A)
    r = client.post("/messages", json={"title": "Hello", "notification_id": notification_id, "actionable": True})
    assert (r.status_code, fcm.calls[0][0].category) == (201, "12")  # once: stored, then a 500 and no push
