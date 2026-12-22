import asyncio
import json
from datetime import datetime

import httpx2
import pytest
from fastapi.testclient import TestClient

from app import auth, main
from app.main import CODE_TRIES, create_app

EMAIL = "sam@example.com"


@pytest.fixture
def user(raw_db):
    """One record in the users collection, in the shape the real one has."""
    doc = {
        "username": "sam",
        "email": EMAIL,
        "firstName": "Sam",
        "lastName": "Lee",
        # Left from before roles were records; nothing reads it any more, so this user has no role.
        "role": "admin",
        # Left from before login by emailed code; nothing reads it any more.
        "password": "$argon2id$v=19$left-in-an-old-record",
    }
    raw_db.users.insert_one(doc)  # adds doc["_id"]
    return doc


@pytest.fixture
def clerk(monkeypatch):
    """Stands in for Clerk: lists the usernames a ticket was asked for."""
    asked = []

    async def fake_ticket(http, secret_key, user):
        asked.append(user["username"])
        return "ticket-123"

    monkeypatch.setattr(auth, "clerk_ticket", fake_ticket)
    return asked


@pytest.fixture
def mailed(monkeypatch):
    """Stands in for the mail server: lists (receiver, code) for every code sent."""
    sent = []
    monkeypatch.setattr(main, "mail_send", lambda receiver, subject, code: sent.append((receiver, code)))
    return sent


def ask_for_code(client, email=EMAIL):
    return client.post("/login", json={"email": email})


def verify(client, code, email=EMAIL):
    return client.post("/login/verify", json={"email": email, "code": code})


def wrong(code):
    return "000000" if code != "000000" else "111111"


def test_emailed_code_gets_a_ticket_once(client, user, clerk, mailed):
    r = ask_for_code(client)
    assert (r.status_code, r.json()) == (200, {"status": "sent"})
    [(receiver, code)] = mailed
    assert receiver == EMAIL
    assert len(code) == 6 and code.isdigit()

    r = verify(client, code)
    assert r.status_code == 200
    assert r.json() == {
        "ticket": "ticket-123",
        "user": {
            "id": str(user["_id"]),
            "username": "sam",
            "email": EMAIL,
            "first_name": "Sam",
            "last_name": "Lee",
            # The role text an old record still holds is not a role: the user has none.
            "role_id": None,
            "role": None,
            "group_ids": [],
            "groups": [],
        },
    }
    assert "argon2" not in r.text  # the user's record, never its password hash
    assert clerk == ["sam"]

    assert verify(client, code).status_code == 401
    assert clerk == ["sam"]


def test_sign_in_answer_carries_the_users_role_as_its_id_and_its_slug(client, user, clerk, mailed, raw_db):
    night = str(raw_db.groups.insert_one({"name": "Night shift", "slug": "night"}).inserted_id)
    role_id = str(raw_db.roles.insert_one({"slug": "owner", "groupId": night}).inserted_id)  # a role is in one group
    raw_db.users.update_one({"_id": user["_id"]}, {"$set": {"roleId": role_id}})  # as PUT /users/{id} stores it
    ask_for_code(client)
    answer = verify(client, mailed[0][1]).json()["user"]
    # The slug comes from the role's record, not from the "admin" the user's own record still holds.
    assert (answer["role_id"], answer["role"]) == (role_id, "owner")


def test_sign_in_answer_carries_every_group_the_user_is_in(client, user, clerk, mailed, raw_db):
    night = raw_db.groups.insert_one({"name": "Night shift", "slug": "night"}).inserted_id
    day = raw_db.groups.insert_one({"name": "Day shift", "slug": "day"}).inserted_id
    raw_db.users.update_one({"_id": user["_id"]}, {"$set": {"groupIds": [str(night), str(day)]}})
    ask_for_code(client)
    answer = verify(client, mailed[0][1]).json()["user"]
    assert answer["group_ids"] == [str(night), str(day)]
    me = {"id": str(user["_id"]), "username": "sam", "first_name": "Sam", "last_name": "Lee"}
    assert answer["groups"] == [
        {"id": str(night), "name": "Night shift", "slug": "night", "notifications": [], "users": [me]},
        {"id": str(day), "name": "Day shift", "slug": "day", "notifications": [], "users": [me]},
    ]

    raw_db.groups.delete_one({"_id": night})  # a group that is gone doesn't stop the sign-in
    ask_for_code(client)
    assert [group["name"] for group in verify(client, mailed[1][1]).json()["user"]["groups"]] == ["Day shift"]


def test_each_group_in_the_sign_in_answer_carries_its_notifications_in_full(client, user, clerk, mailed, raw_db):
    # A notification's record names the application it belongs to.
    depot = str(raw_db.applications.insert_one({"name": "Depot", "slug": "depot"}).inserted_id)
    tank, gate, board = (
        str(raw_db.notifications.insert_one({"name": name, "slug": slug, "applicationId": depot}).inserted_id)
        for name, slug in (("Tank Gauge", "tank-gauge"), ("ANPR Gate", "anpr-gate"), ("Price Board", "price-board"))
    )
    # A group's record lists the notifications it connects to.
    night = str(raw_db.groups.insert_one({"name": "night", "slug": "night", "notificationIds": [tank, gate]}).inserted_id)
    day = str(raw_db.groups.insert_one({"name": "day", "slug": "day", "notificationIds": [tank]}).inserted_id)
    raw_db.groups.insert_one({"name": "other", "slug": "other", "notificationIds": [board]})  # not the user's
    raw_db.users.update_one({"_id": user["_id"]}, {"$set": {"groupIds": [night, day]}})
    ask_for_code(client)
    by_name = {group["name"]: group for group in verify(client, mailed[0][1]).json()["user"]["groups"]}

    # Each in the form GET /notifications lists them: with its application and the groups it is in.
    in_full = {"id": tank, "name": "Tank Gauge", "slug": "tank-gauge", "application_id": depot, "group_ids": [night, day]}
    assert by_name["night"]["notificationIds"] == [tank, gate]  # as the groups collection has it
    assert by_name["night"]["notifications"] == [  # a group has many notifications, by name
        {"id": gate, "name": "ANPR Gate", "slug": "anpr-gate", "application_id": depot, "group_ids": [night]},
        in_full,
    ]
    assert by_name["day"]["notifications"] == [in_full]  # and a notification is in many groups


def test_each_group_in_the_sign_in_answer_lists_its_users(client, user, clerk, mailed, raw_db):
    night = str(raw_db.groups.insert_one({"name": "night", "slug": "night"}).inserted_id)
    other = str(raw_db.groups.insert_one({"name": "other", "slug": "other"}).inserted_id)
    raw_db.users.update_one({"_id": user["_id"]}, {"$set": {"groupIds": [night]}})
    admin = str(raw_db.roles.insert_one({"slug": "admin", "groupId": night}).inserted_id)
    alex = {"username": "alex", "email": "alex@example.com", "roleId": admin, "password": "x", "groupIds": [night, other]}
    raw_db.users.insert_one(alex)  # adds alex["_id"]
    raw_db.users.insert_one({"username": "kim", "groupIds": [other]})  # not in the user's group
    ask_for_code(client)
    (group,) = verify(client, mailed[0][1]).json()["user"]["groups"]
    # By username, and no more than Settings lists: not their email, role, password or other groups.
    assert group["users"] == [
        {"id": str(alex["_id"]), "username": "alex", "first_name": None, "last_name": None},
        {"id": str(user["_id"]), "username": "sam", "first_name": "Sam", "last_name": "Lee"},
    ]


def test_the_sign_in_answer_can_be_asked_for_again(client, user, clerk, mailed, raw_db):
    night = str(raw_db.groups.insert_one({"name": "night", "slug": "night"}).inserted_id)
    raw_db.users.update_one({"_id": user["_id"]}, {"$set": {"groupIds": [night]}})
    ask_for_code(client)
    signed_in = verify(client, mailed[0][1]).json()["user"]
    assert signed_in["groups"][0]["users"][0]["username"] == "sam"
    r = client.get(f"/users/{user['_id']}/detail")
    assert (r.status_code, r.json()) == (200, signed_in)  # what the app keeps, as it is now
    assert client.get(f"/users/{'0' * 24}/detail").status_code == 404
    assert client.get("/users/not-an-id/detail").status_code == 422


def test_notification_ids_a_group_keeps_as_object_ids_are_answered_as_text(client, user, clerk, mailed, raw_db):
    tank = raw_db.notifications.insert_one({"name": "Tank Gauge", "slug": "tank-gauge"}).inserted_id
    # A group keeps its notifications' ids as text; one put in by hand may have them as ObjectIds.
    night = str(raw_db.groups.insert_one({"name": "night", "slug": "night", "notificationIds": [tank]}).inserted_id)
    raw_db.users.update_one({"_id": user["_id"]}, {"$set": {"groupIds": [night]}})
    ask_for_code(client)
    r = verify(client, mailed[0][1])
    assert r.status_code == 200
    signed_in = r.json()["user"]
    (group,) = signed_in["groups"]
    assert group["notificationIds"] == [str(tank)]
    assert [n["id"] for n in group["notifications"]] == [str(tank)]  # and its notification is still found
    r = client.get(f"/users/{user['_id']}/detail")
    assert (r.status_code, r.json()) == (200, signed_in)  # the same when asked for again


def test_unknown_email_is_sent_nothing(client, user, clerk, mailed):
    assert ask_for_code(client, "nobody@example.com").status_code == 401
    assert mailed == []
    assert verify(client, "123456", "nobody@example.com").status_code == 401
    assert clerk == []


def test_a_wrong_code_leaves_the_right_one_working(client, user, clerk, mailed):
    ask_for_code(client)
    code = mailed[0][1]
    assert verify(client, wrong(code)).status_code == 401
    assert clerk == []
    assert verify(client, code).status_code == 200


def test_too_many_wrong_codes_use_the_code_up(client, user, clerk, mailed):
    ask_for_code(client)
    code = mailed[0][1]
    for _ in range(CODE_TRIES):
        assert verify(client, wrong(code)).status_code == 401
    assert verify(client, code).status_code == 401
    assert clerk == []


def test_expired_code_is_refused(client, user, clerk, mailed, raw_db):
    ask_for_code(client)
    raw_db.login_codes.update_one({"_id": EMAIL}, {"$set": {"expires_at": datetime(2000, 1, 1)}})
    assert verify(client, mailed[0][1]).status_code == 401
    assert clerk == []


def test_a_new_code_replaces_the_old_one(client, user, clerk, mailed, monkeypatch):
    codes = iter(["111111", "222222"])
    monkeypatch.setattr(main, "get_random_code", lambda: next(codes))
    ask_for_code(client)
    ask_for_code(client)
    assert verify(client, "111111").status_code == 401
    assert verify(client, "222222").status_code == 200


def test_a_code_only_works_for_the_address_it_was_sent_to(client, user, clerk, mailed, raw_db):
    raw_db.users.insert_one({"username": "kim", "email": "kim@example.com"})
    ask_for_code(client)
    assert verify(client, mailed[0][1], "kim@example.com").status_code == 401
    assert clerk == []


def test_empty_fields_are_refused_before_any_check(client, user, clerk, mailed):
    assert ask_for_code(client, "").status_code == 422
    assert verify(client, "").status_code == 422
    assert verify(client, "123456", "").status_code == 422
    assert mailed == []


def test_clerk_trouble_is_a_502_and_keeps_the_code(client, user, mailed, monkeypatch, raw_db):
    async def down(http, secret_key, user):
        raise httpx2.ConnectError("no route to host")

    monkeypatch.setattr(auth, "clerk_ticket", down)
    ask_for_code(client)
    assert verify(client, mailed[0][1]).status_code == 502
    assert raw_db.login_codes.count_documents({"_id": EMAIL}) == 1


def test_mail_trouble_is_a_502_that_keeps_the_reason_to_the_log(client, user, monkeypatch):
    def down(receiver, subject, code):
        raise OSError("mailbox password refused")

    monkeypatch.setattr(main, "mail_send", down)
    r = ask_for_code(client)
    assert r.status_code == 502
    assert "password" not in r.text


def test_no_login_without_the_clerk_key(test_settings, raw_db, user, clerk, mailed):
    raw_db.users.update_one({"_id": user["_id"]}, {"$unset": {"role": ""}})  # a server does not start on a role still kept as text
    settings = test_settings.model_copy(update={"clerk_secret_key": None})
    with TestClient(create_app(settings)) as c:
        assert ask_for_code(c).status_code == 503
    assert mailed == []


def fake_clerk_api(existing_users):
    """Clerk's Backend API with these users already in it. Returns a client and the requests it got."""
    seen: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        if request.method == "GET":
            return httpx2.Response(200, json=existing_users)
        if request.url.path == "/v1/users":
            return httpx2.Response(200, json={"id": "user_new"})
        return httpx2.Response(200, json={"token": "ticket-123"})

    return httpx2.AsyncClient(transport=httpx2.MockTransport(handle)), seen


def test_first_login_makes_the_clerk_user_without_sending_the_hash(user):
    http, seen = fake_clerk_api([])
    assert asyncio.run(auth.clerk_ticket(http, "sk_test_fake", user)) == "ticket-123"

    lookup, create, token = seen
    assert lookup.url.params["external_id"] == str(user["_id"])
    assert all(r.headers["authorization"] == "Bearer sk_test_fake" for r in seen)
    made = json.loads(create.content)
    assert (made["external_id"], made["username"]) == (str(user["_id"]), "sam")
    assert user["password"] not in create.content.decode()
    assert json.loads(token.content)["user_id"] == "user_new"


def test_later_logins_reuse_the_clerk_user(user):
    http, seen = fake_clerk_api([{"id": "user_old"}])
    assert asyncio.run(auth.clerk_ticket(http, "sk_test_fake", user)) == "ticket-123"

    assert [(r.method, r.url.path) for r in seen] == [("GET", "/v1/users"), ("POST", "/v1/sign_in_tokens")]
    assert json.loads(seen[1].content)["user_id"] == "user_old"


def test_a_refusal_from_clerk_is_raised(user):
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(lambda request: httpx2.Response(401)))
    with pytest.raises(httpx2.HTTPStatusError):
        asyncio.run(auth.clerk_ticket(http, "sk_test_wrong", user))
