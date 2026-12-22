import uuid
from datetime import datetime, timezone

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient

from app.main import create_app
from app.push import Pusher

from .conftest import API_KEY

NO_SUCH_ID = "0" * 24


def new_device() -> str:
    return uuid.uuid4().hex


def send(client, title="Hello", body="World", device_id=None, **kwargs):
    payload = {"title": title, "body": body}
    if device_id is not None:
        payload["device_id"] = device_id
    return client.post("/messages", json=payload, **kwargs)


def ids(messages):
    return [m["id"] for m in messages]


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_sent_message_is_stored_and_returned(client):
    r = send(client, "Hello", "World")
    assert r.status_code == 201
    msg = r.json()
    assert msg["title"] == "Hello"
    assert msg["body"] == "World"
    assert msg["device_id"] is None
    assert msg["delivered"] == 0
    assert msg["id"] and msg["created_at"]

    stored = client.get("/messages").json()
    assert ids(stored) == [msg["id"]]
    assert stored[0]["created_at"] == msg["created_at"]


def test_device_history_has_broadcasts_and_its_own_messages_newest_first(client):
    a, b = new_device(), new_device()
    m1 = send(client, "to all").json()
    m2 = send(client, "to a", device_id=a).json()
    send(client, "to b", device_id=b)
    m4 = send(client, "to all again").json()

    history = client.get("/messages", params={"device_id": a}).json()
    assert ids(history) == [m4["id"], m2["id"], m1["id"]]


def test_history_without_device_has_only_broadcasts(client):
    send(client, "to a", device_id=new_device())
    everyone = send(client, "to all").json()
    assert ids(client.get("/messages").json()) == [everyone["id"]]


def test_history_limit(client):
    for i in range(5):
        send(client, f"m{i}")
    titles = [m["title"] for m in client.get("/messages", params={"limit": 2}).json()]
    assert titles == ["m4", "m3"]


def test_history_and_search_come_a_page_at_a_time(client):
    sent = [send(client, f"m{i}", "tank low" if i != 2 else "all fine").json()["id"] for i in range(5)]
    m0, m1, m2, m3, m4 = sent

    def history(**params):
        return ids(client.get("/messages", params={"limit": 2, **params}).json())

    def search(**fields):
        return ids(client.post("/messages/keyword", json={"value": "TANK", "limit": 2, **fields}).json())

    assert history() == [m4, m3]
    assert history(before=m3) == [m2, m1]
    assert history(before=m1) == [m0]
    assert history(before=m0) == []
    # The search has the same pages, of the matches only.
    assert search() == [m4, m3]
    assert search(before=m3) == [m1, m0]
    assert search(before=m0) == []

    no_such_message = "0" * 24
    assert client.get("/messages", params={"before": no_such_message}).status_code == 404
    assert client.post("/messages/keyword", json={"value": "tank", "before": no_such_message}).status_code == 404
    assert client.get("/messages", params={"before": "not an id"}).status_code == 422


def test_search_takes_the_keyword_as_plain_text_and_still_ignores_case(client):
    bracket, dotted, _ = (send(client, title).json()["id"] for title in ("Tank (north) low", "a.c", "abc"))

    def search(value):
        r = client.post("/messages/keyword", json={"value": value})
        return r.status_code, ids(r.json())

    # "(" alone is no pattern at all: read as one, it made the server fail.
    assert search("(") == (200, [bracket])
    assert search("a.c") == (200, [dotted])  # a dot is a dot, not any character: "abc" is no match
    assert search("A.C") == (200, [dotted])
    # The one character MongoDB can't search for is refused, not passed on to fail there.
    assert client.post("/messages/keyword", json={"value": "a\x00"}).status_code == 422


def test_send_validation(client):
    assert send(client, title="").status_code == 422
    assert send(client, device_id="not valid!").status_code == 422


def test_notification_id_is_optional_and_every_message_answers_with_one(client, raw_db):
    # A notification has to belong to an application, so that is made first.
    application_id = client.post("/applications", json={"name": "Depot", "slug": "depot"}).json()["id"]
    tank = {"name": "Tank Gauge", "slug": "tank-gauge", "application_id": application_id}
    notification_id = client.post("/notifications", json=tank).json()["id"]
    # A message saved before messages had a notification_id.
    raw_db.messages.insert_one({"title": "old", "body": "", "device_id": None, "created_at": datetime.now(timezone.utc)})
    without = send(client, "without").json()
    r = client.post("/messages", json={"title": "with", "notification_id": notification_id})
    assert r.status_code == 201
    assert (without["notification_id"], r.json()["notification_id"]) == (None, notification_id)

    listed = {m["title"]: m["notification_id"] for m in client.get("/messages").json()}
    assert listed == {"old": None, "without": None, "with": notification_id}

    # Not a notification's id, or not an id at all: refused, and nothing is saved.
    assert client.post("/messages", json={"title": "x", "notification_id": "0" * 24}).status_code == 422
    assert client.post("/messages", json={"title": "x", "notification_id": "tank"}).status_code == 422
    # An application is not a notification, so its id names none.
    r = client.post("/messages", json={"title": "x", "notification_id": application_id})
    assert (r.status_code, r.json()["detail"]) == (422, f"No notification with id {application_id}")
    assert len(client.get("/messages").json()) == 3


def test_the_old_name_application_id_is_still_taken_when_sending_and_answers_as_notification_id(client, raw_db):
    application_id = client.post("/applications", json={"name": "Depot", "slug": "depot"}).json()["id"]
    tank, gate = (
        client.post("/notifications", json={"name": name, "slug": "x", "application_id": application_id}).json()["id"]
        for name in ("Tank Gauge", "ANPR Gate")
    )
    # A sender that still uses the name from before applications were renamed notifications.
    r = client.post("/messages", json={"title": "new", "application_id": tank})
    assert (r.status_code, r.json()["notification_id"]) == (201, tank)
    saved = raw_db.messages.find_one({"title": "new"})
    assert saved["notification_id"] == tank and "application_id" not in saved  # stored under the new name only
    # Sent under both names, the new one counts.
    r = client.post("/messages", json={"title": "both", "notification_id": gate, "application_id": tank})
    assert (r.status_code, r.json()["notification_id"]) == (201, gate)
    # Checked like the new name: an application's id names no notification.
    r = client.post("/messages", json={"title": "x", "application_id": application_id})
    assert (r.status_code, r.json()["detail"]) == (422, f"No notification with id {application_id}")
    # Both names are taken in camelCase too, as the other collections spell their ids: ignored, the message would be about none.
    for name in ("notificationId", "applicationId"):
        r = client.post("/messages", json={"title": name, name: tank})
        assert (r.status_code, r.json()["notification_id"]) == (201, tank)
        assert raw_db.messages.find_one({"title": name})["notification_id"] == tank

    # A stored message is read by the new name only: move_old_data.py renames the field on the old ones.
    old = {"title": "old", "body": "", "device_id": None, "created_at": datetime.now(timezone.utc)}
    raw_db.messages.insert_one(old | {"application_id": tank})
    listed = client.get("/messages").json()
    assert {m["title"]: m["notification_id"] for m in listed} == {
        "old": None, "applicationId": tank, "notificationId": tank, "both": gate, "new": tank,
    }
    assert all("application_id" not in m for m in listed)  # no answer has the old name


def test_a_notification_id_kept_as_an_objectid_is_answered_as_text(client, raw_db):
    notification_id = ObjectId()
    # Put in by hand: the server itself keeps the id as text.
    by_hand = {"title": "by hand", "body": "", "device_id": None, "created_at": datetime.now(timezone.utc)}
    message_id = raw_db.messages.insert_one(by_hand | {"notification_id": notification_id}).inserted_id
    listed = client.get("/messages").json()
    assert [m["notification_id"] for m in listed] == [str(notification_id)]
    assert client.get(f"/messages/{message_id}").json() == listed[0]


def test_api_key_protects_sending_but_not_reading(secured_client):
    assert send(secured_client).status_code == 401
    assert send(secured_client, headers={"X-API-Key": "wrong"}).status_code == 401
    assert send(secured_client, headers={"X-API-Key": API_KEY}).status_code == 201
    assert secured_client.get("/devices").status_code == 401
    assert secured_client.get("/devices", headers={"X-API-Key": API_KEY}).status_code == 200
    # The phone app reads without a key.
    assert secured_client.get("/messages").status_code == 200


def test_search_needs_the_api_key(secured_client):
    # It answers messages sent to any one device, which GET /messages does not without that device's id.
    assert secured_client.post("/messages/keyword", json={"value": "x"}).status_code == 401
    r = secured_client.post("/messages/keyword", json={"value": "x"}, headers={"X-API-Key": API_KEY})
    assert (r.status_code, r.json()) == (200, [])


def test_one_message_is_read_changed_and_deleted_only_with_the_api_key(secured_client):
    key = {"X-API-Key": API_KEY}
    one = f"/messages/{send(secured_client, headers=key).json()['id']}"
    assert secured_client.get(one).status_code == 401  # it is there, the key is not
    assert secured_client.put(one, json={"title": "Changed"}).status_code == 401
    assert secured_client.delete(one).status_code == 401
    assert secured_client.delete(one, headers={"X-API-Key": "wrong"}).status_code == 401
    # Nothing was changed or removed without the key, and the list is still read without one.
    r = secured_client.get("/messages")
    assert (r.status_code, [m["title"] for m in r.json()]) == (200, ["Hello"])

    assert secured_client.get(one, headers=key).status_code == 200
    assert secured_client.put(one, json={"title": "Changed"}, headers=key).status_code == 200
    assert secured_client.delete(one, headers=key).status_code == 204


def test_one_message_is_read_by_id_as_the_list_has_it_whoever_it_was_sent_to(client):
    device = new_device()
    send(client, "to all")
    send(client, "to one", device_id=device)
    listed = client.get("/messages", params={"device_id": device}).json()
    assert [m["title"] for m in listed] == ["to one", "to all"]
    for message in listed:
        r = client.get(f"/messages/{message['id']}")  # by its id alone: no device is named, unlike in the list
        assert (r.status_code, r.json()) == (200, message)

    r = client.get(f"/messages/{NO_SUCH_ID}")
    assert (r.status_code, r.json()) == (404, {"detail": f"No message with id {NO_SUCH_ID}"})
    assert client.get("/messages/not-an-id").status_code == 422


def test_a_message_is_changed_only_in_the_fields_sent(client, raw_db):
    application_id = client.post("/applications", json={"name": "Depot", "slug": "depot"}).json()["id"]
    tank = {"name": "Tank Gauge", "slug": "tank-gauge", "application_id": application_id}
    notification_id = client.post("/notifications", json=tank).json()["id"]
    device = new_device()
    one = f"/messages/{send(client, 'Hello', 'World', device_id=device).json()['id']}"
    message, stored = client.get(one).json(), raw_db.messages.find_one()
    assert message["short_body"] == "World"  # none was sent, so it was made from the body

    for sent, follows in (
        ({"title": "Changed"}, {}),
        ({"body": "x" * 60}, {"short_body": "x" * 50}),  # the preview was cut from the old body, so it is cut from the new one
        ({"body": ""}, {"short_body": ""}),  # empty is a value
        ({"short_body": "Preview"}, {}),
        ({"body": "A new body"}, {}),  # a preview the sender wrote stays when the body changes
        ({"short_body": ""}, {}),  # it can be emptied
        ({"notification_id": notification_id}, {}),  # kept as text, as a message sent with it has it
        ({"title": "t" * 200, "body": "b" * 4000, "short_body": "s" * 1000}, {}),  # the longest of each
    ):
        r = client.put(one, json=sent)
        # The answer and the record are what they were, but for what was sent and what follows from it.
        message, stored = message | sent | follows, stored | sent | follows
        assert (r.status_code, r.json()) == (200, message), sent
        assert raw_db.messages.find_one() == stored, sent

    # null is no value, so the field keeps what it has: but for the notification, which null takes away.
    for sent, changed in (
        ({"title": "Last", "body": None, "short_body": None}, {"title": "Last"}),
        ({"notification_id": None}, {"notification_id": None}),  # about no notification now: a change by itself
    ):
        r = client.put(one, json=sent)
        message, stored = message | changed, stored | changed
        assert (r.status_code, r.json()) == (200, message), sent
        assert raw_db.messages.find_one() == stored, sent
    # A phone has the change when it next reads its messages.
    assert client.get("/messages", params={"device_id": device}).json() == [r.json()]


def test_message_change_refusals(client, raw_db):
    one = f"/messages/{send(client).json()['id']}"
    stored = raw_db.messages.find_one()
    for refused in (
        {"title": ""},
        {"title": "t" * 201},
        {"body": "b" * 4001},
        {"short_body": "s" * 1001},
        {"notification_id": "tank-gauge"},  # a slug is no id
        # Any other field is refused, not ignored: the good title sent with each would be a change by itself.
        {"title": "x", "device_id": new_device()},  # who it was sent to can't be changed
        {"title": "x", "image_path": "/mnt/anpr/entry/2026-12-08/15-16-47@510/1RS3CO.jpg"},  # nor can its pictures
        {"title": "x", "actionable": True},
        {"title": "x", "colour": "red"},
        {"title": "x", "application_id": NO_SUCH_ID},  # the old name is for senders: a change uses the new one
    ):
        assert client.put(one, json=refused).status_code == 422, refused
    for nothing in ({}, {"title": None}):
        r = client.put(one, json=nothing)
        assert (r.status_code, r.json()) == (422, {"detail": "Nothing to change: send at least one field"}), nothing
    r = client.put(one, json={"title": "x", "notification_id": NO_SUCH_ID})
    assert (r.status_code, r.json()) == (422, {"detail": f"No notification with id {NO_SUCH_ID}"})
    assert raw_db.messages.find_one() == stored  # not even the good title of a refused body was stored

    r = client.put(f"/messages/{NO_SUCH_ID}", json={"title": "x"})
    assert (r.status_code, r.json()) == (404, {"detail": f"No message with id {NO_SUCH_ID}"})
    assert client.put("/messages/not-an-id", json={"title": "x"}).status_code == 422
    assert raw_db.messages.count_documents({}) == 1  # a change never makes a message


def test_delete_removes_one_message_and_leaves_the_others_as_they_are(client, raw_db):
    kept, gone = (send(client, title).json()["id"] for title in ("kept", "gone"))
    others = list(raw_db.messages.find({"title": "kept"}))

    r = client.delete(f"/messages/{gone}")
    assert (r.status_code, r.content) == (204, b"")
    assert ids(client.get("/messages").json()) == [kept]
    for method in (client.get, client.delete):  # already gone
        r = method(f"/messages/{gone}")
        assert (r.status_code, r.json()) == (404, {"detail": f"No message with id {gone}"})
    assert client.delete("/messages/not-an-id").status_code == 422
    assert list(raw_db.messages.find()) == others


def test_startup_refuses_a_database_still_in_the_shape_from_before_notifications(test_settings, raw_db, fcm, apns):
    def start():
        """Starts a server of its own and answers its health status."""
        with TestClient(create_app(test_settings, pusher=Pusher(fcm=fcm, apns=apns))) as c:
            return c.get("/health").status_code

    link = {"applicationId": "a" * 24, "userId": "b" * 24, "operations": ["read"]}
    sent = {"title": "old", "body": "", "device_id": None, "created_at": datetime.now(timezone.utc)}
    raw_db.create_collection("application_users")
    try:
        assert start() == 200  # the old collection, but empty: nothing in it to lose
        for collection, old_record, named in (
            ("application_users", link, "1 record(s) in application_users"),
            # The collection renamed by hand, its records not.
            ("notification_users", link | {"notificationId": "a" * 24}, "1 record(s) of notification_users that still say applicationId"),
            # The old list, even an empty one.
            ("groups", {"name": "Yard", "slug": "yard", "applicationIds": []}, "applicationIds on the group(s) Yard"),
            ("messages", sent | {"application_id": None}, "messages that still say applicationId or application_id"),
            ("messages", sent | {"applicationId": "a" * 24}, "messages that still say applicationId or application_id"),
            # The role as text, with no role record (a roleId typed in empty is none either): served, the user would have no role.
            ("users", {"username": "old", "role": "owner", "roleId": None}, "1 user(s) whose role is still text"),
            ("users", {"username": "old", "role": "owner", "roleId": ""}, "1 user(s) whose role is still text"),
        ):
            raw_db[collection].insert_one(dict(old_record))
            # Served as they are, these records would be read as nothing: the server says what it found and how to move it.
            with pytest.raises(RuntimeError, match="move_old_data.py") as refused:
                start()
            assert named in str(refused.value), collection
            assert raw_db[collection].count_documents(old_record) == 1  # a refused start changes nothing
            raw_db[collection].delete_many({})
        # A group that also has the list under its new name is not an old one: the old list is just not read.
        raw_db.groups.insert_one({"name": "Yard", "slug": "yard", "applicationIds": ["a" * 24], "notificationIds": []})
        assert start() == 200
        # Renamed by hand, records and all: the old unique index is still on it, and takes a user's second link for a repeat.
        raw_db.notification_users.create_index([("applicationId", 1), ("userId", 1)], unique=True)
        with pytest.raises(RuntimeError, match="the index notification_users had as application_users"):
            start()
    finally:
        raw_db.drop_collection("application_users")
        if "applicationId_1_userId_1" in raw_db.notification_users.index_information():
            raw_db.notification_users.drop_index("applicationId_1_userId_1")
