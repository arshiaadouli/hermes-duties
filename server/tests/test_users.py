import asyncio

import httpx2
import pytest
from bson import ObjectId
from fastapi.testclient import TestClient

from app import auth
from app.main import create_app

from .conftest import API_KEY

# A password hash as records from before login by emailed code still hold one.
OLD_HASH = "$argon2id$v=19$left-in-an-old-record"
NO_SUCH_ID = "0" * 24


@pytest.fixture(autouse=True)
def clerk_removed(monkeypatch):
    """Stands in for Clerk: lists the users whose Clerk account was asked to be removed."""
    removed = []

    async def fake_delete(http, secret_key, user):
        removed.append(str(user["_id"]))

    monkeypatch.setattr(auth, "delete_clerk_user", fake_delete)
    return removed


@pytest.fixture(autouse=True)
def clerk_renamed(monkeypatch):
    """Stands in for Clerk: lists (user id, new username) for each Clerk account asked to be renamed."""
    renamed = []

    async def fake_rename(http, secret_key, user_id, username):
        renamed.append((user_id, username))

    monkeypatch.setattr(auth, "rename_clerk_user", fake_rename)
    return renamed


def create(client, username="sam", **kwargs):
    body = {"username": username, "first_name": "Sam", "last_name": "Lee"}
    return client.post("/users", json=body, **kwargs)


def stored(raw_db, username="sam"):
    return raw_db.users.find_one({"username": username})


def new_role(client):
    """Makes a group and the role "admin" in it, and answers the role's id: a role has to be in a group."""
    group_id = client.post("/groups", json={"name": "Night shift", "slug": "night"}).json()["id"]
    return client.post("/roles", json={"slug": "admin", "group_id": group_id}).json()["id"]


def test_created_user_is_stored_with_the_email_login_sends_the_code_to(client, raw_db):
    body = {"username": "sam", "email": "sam@example.com", "first_name": "Sam", "last_name": "Lee"}
    r = client.post("/users", json=body | {"password": "right-password"})
    assert r.status_code == 201
    assert r.json() == {
        "id": str(stored(raw_db)["_id"]),
        "username": "sam", "email": "sam@example.com", "first_name": "Sam", "last_name": "Lee",
        "role_id": None, "role": None, "group_ids": [],
    }

    user = stored(raw_db)
    assert (user["firstName"], user["lastName"]) == ("Sam", "Lee")  # the collection's own names
    assert user["email"] == "sam@example.com"
    assert "password" not in user  # a user has none: one that is sent is not kept


def test_username_can_be_taken_once(client, raw_db):
    assert create(client).status_code == 201
    assert client.post("/users", json={"username": "sam", "first_name": "Other"}).status_code == 409
    assert raw_db.users.count_documents({}) == 1
    assert stored(raw_db)["firstName"] == "Sam"  # the first user is untouched


def test_update_changes_only_what_is_sent(client, raw_db):
    user_id = create(client).json()["id"]

    r = client.put(f"/users/{user_id}", json={"last_name": "Li"})
    assert r.status_code == 200
    assert r.json() == {
        "id": user_id,
        "username": "sam", "email": None, "first_name": "Sam", "last_name": "Li",
        "role_id": None, "role": None, "group_ids": [],
    }
    assert (stored(raw_db)["firstName"], stored(raw_db)["lastName"]) == ("Sam", "Li")  # first name left out, so kept


def test_update_gives_the_user_a_role(client, raw_db):
    user_id = create(client).json()["id"]
    role_id = new_role(client)
    assert client.put(f"/users/{user_id}", json={"role_id": role_id}).json()["role_id"] == role_id
    assert stored(raw_db)["roleId"] == role_id  # the collection's own name: the role's id, as text


def test_a_user_can_be_created_with_an_existing_role(client, raw_db):
    role_id = new_role(client)
    r = client.post("/users", json={"username": "sam", "role_id": role_id})
    assert (r.status_code, r.json()["role_id"]) == (201, role_id)
    assert stored(raw_db)["roleId"] == role_id  # the role's id as text, as an update stores it

    r = client.post("/users", json={"username": "amy", "role_id": NO_SUCH_ID})
    assert (r.status_code, r.json()) == (422, {"detail": f"No role with id {NO_SUCH_ID}"})
    assert client.post("/users", json={"username": "amy", "role_id": "admin"}).status_code == 422  # a slug is no id
    assert stored(raw_db, "amy") is None  # a refused user is not stored


def test_every_answer_about_a_user_carries_their_roles_slug_as_text(client):
    group_id = client.post("/groups", json={"name": "Night shift", "slug": "night"}).json()["id"]
    role_id = client.post("/roles", json={"slug": "admin", "group_id": group_id}).json()["id"]
    r = client.post("/users", json={"username": "sam", "role_id": role_id, "group_ids": [group_id]})
    sam = r.json()
    # role: the text the app shows for a member and compares with "owner", as before roles were records.
    assert (r.status_code, sam["role_id"], sam["role"]) == (201, role_id, "admin")
    amy = client.post("/users", json={"username": "amy", "group_ids": [group_id]}).json()
    assert (amy["role_id"], amy["role"]) == (None, None)

    one = f"/users/{sam['id']}"
    for r in (
        client.get("/users"),
        client.get(f"/groups/{group_id}/users"),
        client.get("/groups/users", params={"group_ids": group_id}),
    ):
        assert (r.status_code, r.json()) == (200, [amy, sam])
    assert client.get(one).json() == sam
    assert client.put(one, json={"last_name": "Li"}).json() == sam | {"last_name": "Li"}
    # The slug is read from the role each time: a renamed role shows at once, and a role taken away is none.
    assert client.put(f"/roles/{role_id}", json={"slug": "owner"}).status_code == 200
    assert client.get(one).json()["role"] == "owner"
    r = client.put(one, json={"role_id": None})
    assert (r.status_code, r.json()["role_id"], r.json()["role"]) == (200, None, None)


def test_update_with_role_id_null_takes_the_role_away(client, raw_db):
    user_id = create(client).json()["id"]
    role_id = new_role(client)
    assert client.put(f"/users/{user_id}", json={"role_id": role_id}).status_code == 200
    r = client.delete(f"/roles/{role_id}")
    assert (r.status_code, r.json()) == (
        409, {"detail": "1 user(s) still have this role: give them another role, or none, first"},
    )

    r = client.put(f"/users/{user_id}", json={"role_id": None})  # the one null that is a value: alone it is a change
    assert (r.status_code, r.json()["role_id"]) == (200, None)
    assert stored(raw_db)["roleId"] is None
    r = client.get(f"/users/{user_id}/detail")
    assert (r.status_code, r.json()["role_id"], r.json()["role"]) == (200, None, None)
    assert client.put(f"/users/{user_id}", json={"role_id": None}).status_code == 200  # no role to take is no error
    assert client.delete(f"/roles/{role_id}").status_code == 204  # nobody has it any more


def test_a_change_of_role_takes_a_role_text_from_before_roles_off_the_record(client, raw_db):
    user_id = create(client).json()["id"]
    role_id = new_role(client)
    raw_db.users.update_one({}, {"$set": {"role": "owner", "roleId": role_id}})  # a record from before roles, given a role since
    assert client.put(f"/users/{user_id}", json={"last_name": "Li"}).status_code == 200
    assert stored(raw_db)["role"] == "owner"  # no change of role: the text is left alone
    assert client.put(f"/users/{user_id}", json={"role_id": None}).status_code == 200
    # Left beside the role taken away, the text would read as a record nobody moved: the server would
    # refuse its next start, and move_old_data.py would hand the user the role of that text.
    assert "role" not in stored(raw_db) and stored(raw_db)["roleId"] is None


def test_null_for_any_field_but_role_id_keeps_its_value(client, raw_db):
    user_id = create(client).json()["id"]
    as_it_was = stored(raw_db)
    for field in ("username", "email", "first_name", "last_name", "group_ids"):
        r = client.put(f"/users/{user_id}", json={field: None})  # alone, so nothing is left to change
        assert (r.status_code, r.json()) == (422, {"detail": "Nothing to change: send at least one field"}), field

    r = client.put(f"/users/{user_id}", json={"first_name": None, "last_name": "Li"})
    assert (r.status_code, r.json()["first_name"], r.json()["last_name"]) == (200, "Sam", "Li")
    assert stored(raw_db) == as_it_was | {"lastName": "Li"}  # nothing was stored as null


def test_a_user_can_be_in_many_existing_groups(client, raw_db):
    night = client.post("/groups", json={"name": "Night shift", "slug": "night"}).json()["id"]
    day = client.post("/groups", json={"name": "Day shift", "slug": "day"}).json()["id"]
    user_id = create(client).json()["id"]

    r = client.put(f"/users/{user_id}", json={"group_ids": [night, day, night]})
    assert (r.status_code, r.json()["group_ids"]) == (200, [night, day])  # each group once
    assert stored(raw_db)["groupIds"] == [night, day]  # the collection's own name

    assert client.put(f"/users/{user_id}", json={"group_ids": [day, NO_SUCH_ID]}).status_code == 422  # no such group
    assert stored(raw_db)["groupIds"] == [night, day]

    assert client.put(f"/users/{user_id}", json={"group_ids": []}).json()["group_ids"] == []  # out of every group


def test_a_group_can_have_many_users(client):
    group_id = client.post("/groups", json={"name": "Night shift", "slug": "night"}).json()["id"]
    for username in ("sam", "amy"):
        r = client.post("/users", json={"username": username, "group_ids": [group_id]})
        assert (r.status_code, r.json()["group_ids"]) == (201, [group_id])
    client.post("/users", json={"username": "zed"})  # in no group

    r = client.get(f"/groups/{group_id}/users")
    assert (r.status_code, [u["username"] for u in r.json()]) == (200, ["amy", "sam"])  # by username
    assert r.json()[0] == client.get("/users").json()[0]  # in the form GET /users lists them
    assert client.get(f"/groups/{NO_SUCH_ID}/users").json() == []


def test_search_has_the_users_in_any_of_the_groups_once(client, raw_db):
    night, day, shop = (
        client.post("/groups", json={"name": name, "slug": name}).json()["id"] for name in ("night", "day", "shop")
    )
    client.post("/users", json={"username": "sam", "group_ids": [night, day]})
    client.post("/users", json={"username": "amy", "group_ids": [day]})
    client.post("/users", json={"username": "zed", "group_ids": [shop]})  # in a group not asked for
    client.post("/users", json={"username": "ned"})  # in no group
    # From before many groups: the one id, kept as an ObjectId.
    raw_db.users.insert_one({"username": "old", "groupId": ObjectId(night), "password": OLD_HASH})

    search = lambda *group_ids: client.get("/groups/users", params={"group_ids": group_ids})
    r = search(night, day, NO_SUCH_ID)
    assert (r.status_code, [u["username"] for u in r.json()]) == (200, ["amy", "old", "sam"])  # each once, by username
    assert r.json() == [u for u in client.get("/users").json() if u["username"] in ("amy", "old", "sam")]
    assert [u["username"] for u in search(night).json()] == ["old", "sam"]
    assert search(NO_SUCH_ID).json() == []
    assert client.get("/groups/users").status_code == 422  # no group named


def test_a_user_from_before_many_groups_keeps_their_one_group(client, raw_db):
    raw_db.users.insert_one({"username": "sam", "groupId": "abc"})
    assert client.get("/users").json()[0]["group_ids"] == ["abc"]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"first_name": "Sam"},
        {"username": ""},
        {"username": "sam lee"},
        {"username": "sam", "email": "not-an-address"},
    ],
)
def test_create_user_validation(client, raw_db, body):
    assert client.post("/users", json=body).status_code == 422
    assert raw_db.users.count_documents({}) == 0


def test_update_user_refusals(client, raw_db):
    user_id = create(client).json()["id"]
    as_it_was = stored(raw_db)
    assert client.put(f"/users/{user_id}", json={}).status_code == 422  # nothing to change
    assert client.put(f"/users/{user_id}", json={"password": "new-password"}).status_code == 422  # a user has none
    assert client.put(f"/users/{user_id}", json={"username": "sam lee"}).status_code == 422
    assert client.put(f"/users/{user_id}", json={"email": "not-an-address"}).status_code == 422
    for refused in (
        # The old field: the body takes no field it doesn't know, so the good name sent with it is not stored either.
        {"role": "admin", "last_name": "Li"},
        {"role_id": "admin"},  # a role's slug is not its id
        {"role_id": NO_SUCH_ID},  # no such role
    ):
        assert client.put(f"/users/{user_id}", json=refused).status_code == 422, refused
        assert stored(raw_db) == as_it_was, refused  # each leaves the record as it was
    assert client.put(f"/users/{NO_SUCH_ID}", json={"first_name": "x"}).status_code == 404
    assert client.put("/users/not-an-id", json={"first_name": "x"}).status_code == 422
    assert stored(raw_db)["username"] == "sam" and raw_db.users.count_documents({}) == 1


def test_update_renames_the_user_and_their_clerk_account(client, raw_db, clerk_renamed):
    user_id = create(client).json()["id"]
    changes = {"username": "samuel", "email": "sam@example.com"}

    r = client.put(f"/users/{user_id}", json=changes)
    assert r.status_code == 200
    assert (r.json()["username"], r.json()["email"], r.json()["first_name"]) == ("samuel", "sam@example.com", "Sam")
    assert stored(raw_db, "samuel")["email"] == "sam@example.com"
    assert clerk_renamed == [(user_id, "samuel")]

    # Their own username and email sent again are no change, so Clerk is not asked.
    assert client.put(f"/users/{user_id}", json=changes).status_code == 200
    assert clerk_renamed == [(user_id, "samuel")]
    assert create(client).status_code == 201  # "sam" is free again


def test_a_taken_username_or_email_is_refused(client, raw_db, clerk_renamed):
    user_id = create(client).json()["id"]
    amy_id = create(client, username="amy").json()["id"]
    assert client.put(f"/users/{amy_id}", json={"email": "amy@example.com"}).status_code == 200

    assert client.put(f"/users/{user_id}", json={"username": "amy"}).status_code == 409
    assert client.put(f"/users/{user_id}", json={"email": "amy@example.com"}).status_code == 409
    assert client.post("/users", json={"username": "kim", "email": "amy@example.com"}).status_code == 409
    assert "email" not in stored(raw_db) and raw_db.users.count_documents({"username": "amy"}) == 1
    assert clerk_renamed == []


def test_username_stays_when_clerk_cannot_rename(client, raw_db, monkeypatch):
    async def down(http, secret_key, user_id, username):
        raise httpx2.ConnectError("no route to host")

    monkeypatch.setattr(auth, "rename_clerk_user", down)
    user_id = create(client).json()["id"]
    assert client.put(f"/users/{user_id}", json={"username": "samuel"}).status_code == 502
    assert stored(raw_db) is not None and stored(raw_db, "samuel") is None


def test_users_need_the_api_key(secured_client):
    assert create(secured_client).status_code == 401
    assert secured_client.put(f"/users/{NO_SUCH_ID}", json={"first_name": "x"}).status_code == 401
    assert create(secured_client, headers={"X-API-Key": API_KEY}).status_code == 201
    assert secured_client.get("/users").status_code == 401
    assert secured_client.get(f"/users/{NO_SUCH_ID}").status_code == 401
    assert secured_client.get(f"/users/{NO_SUCH_ID}/detail").status_code == 401
    assert secured_client.get(f"/groups/{NO_SUCH_ID}/users").status_code == 401
    assert secured_client.get("/groups/users", params={"group_ids": NO_SUCH_ID}).status_code == 401
    assert secured_client.delete(f"/users/{NO_SUCH_ID}").status_code == 401
    assert secured_client.get("/users", headers={"X-API-Key": API_KEY}).status_code == 200


def test_a_password_hash_left_in_an_old_record_is_never_answered(client, raw_db):
    user_id = raw_db.users.insert_one({"username": "sam", "password": OLD_HASH}).inserted_id
    answers = [
        client.get("/users"),
        client.get(f"/users/{user_id}"),
        client.put(f"/users/{user_id}", json={"last_name": "Li"}),
    ]
    for r in answers:
        assert r.status_code == 200 and "password" not in r.text and "argon2" not in r.text


def test_a_role_text_left_in_an_old_record_is_never_answered(client, raw_db):
    group_id = client.post("/groups", json={"name": "Night shift", "slug": "night"}).json()["id"]
    # From before roles were records: the role as text, and no roleId.
    user_id = raw_db.users.insert_one({"username": "sam", "role": "admin", "groupIds": [group_id]}).inserted_id
    detail = client.get(f"/users/{user_id}/detail")
    answers = [
        client.get("/users"),
        client.get(f"/users/{user_id}"),
        detail,
        client.get(f"/groups/{group_id}/users"),
        client.get("/groups/users", params={"group_ids": group_id}),
        client.put(f"/users/{user_id}", json={"last_name": "Li"}),
    ]
    for r in answers:
        assert r.status_code == 200 and "admin" not in r.text
    # The detailed answer still has a field called role: the slug of a roles record, so none here.
    assert (detail.json()["role_id"], detail.json()["role"]) == (None, None)


def test_list_has_every_user_by_username_without_passwords(client):
    assert client.get("/users").json() == []
    sam = create(client, "sam").json()
    amy = create(client, "amy").json()
    r = client.get("/users")
    assert r.json() == [amy, sam]
    assert "password" not in r.text and "argon2" not in r.text


def test_one_user_is_read_by_id_without_the_password(client):
    sam = create(client, "sam").json()
    create(client, "amy")
    r = client.get(f"/users/{sam['id']}")
    assert r.json() == sam
    assert "password" not in r.text and "argon2" not in r.text
    assert client.get(f"/users/{NO_SUCH_ID}").status_code == 404
    assert client.get("/users/not-an-id").status_code == 422


def test_detail_carries_the_users_role_id_and_the_slug_of_that_role(client):
    user_id = create(client).json()["id"]
    role_id = new_role(client)
    assert client.put(f"/users/{user_id}", json={"role_id": role_id}).status_code == 200
    r = client.get(f"/users/{user_id}/detail")
    assert r.status_code == 200
    assert r.json() == {
        "id": user_id,
        "username": "sam", "email": None, "first_name": "Sam", "last_name": "Lee",
        "role_id": role_id, "role": "admin",  # the role's slug, as text
        "group_ids": [], "groups": [],
    }


def test_detail_of_a_user_with_no_role_has_role_id_and_role_null(client):
    user_id = create(client).json()["id"]
    r = client.get(f"/users/{user_id}/detail")
    assert (r.status_code, r.json()["role_id"], r.json()["role"]) == (200, None, None)


def test_detail_keeps_the_role_id_and_has_no_role_once_the_role_record_is_gone(client, raw_db):
    user_id = create(client).json()["id"]
    role_id = new_role(client)
    assert client.put(f"/users/{user_id}", json={"role_id": role_id}).status_code == 200
    raw_db.roles.delete_many({})  # by hand: DELETE /roles/{id} refuses a role that a user has
    r = client.get(f"/users/{user_id}/detail")
    assert (r.status_code, r.json()["role_id"], r.json()["role"]) == (200, role_id, None)


def test_a_role_id_that_is_no_id_at_all_is_no_role_and_no_error(client, raw_db):
    user_id = raw_db.users.insert_one({"username": "sam", "roleId": "not-an-id"}).inserted_id  # put in by hand
    r = client.get(f"/users/{user_id}/detail")
    assert (r.status_code, r.json()["role"]) == (200, None)


def test_a_role_id_kept_as_an_object_id_reads_as_text_and_still_finds_the_role(client, raw_db):
    role_id = new_role(client)
    # A user keeps their role's id as text; one put in by hand may have it as an ObjectId.
    user_id = raw_db.users.insert_one({"username": "sam", "roleId": ObjectId(role_id)}).inserted_id
    r = client.get(f"/users/{user_id}/detail")
    assert (r.status_code, r.json()["role_id"], r.json()["role"]) == (200, role_id, "admin")


def test_delete_removes_the_user_and_their_clerk_account(client, raw_db, clerk_removed):
    user_id = create(client).json()["id"]
    raw_db.notification_users.insert_one({"notificationId": NO_SUCH_ID, "userId": user_id, "operations": ["read"]})
    r = client.delete(f"/users/{user_id}")
    assert (r.status_code, r.content) == (204, b"")
    assert stored(raw_db) is None
    assert raw_db.notification_users.count_documents({}) == 0  # what they could do in notifications goes with them
    assert clerk_removed == [user_id]

    assert client.delete(f"/users/{user_id}").status_code == 404  # already gone
    assert client.delete("/users/not-an-id").status_code == 422
    assert clerk_removed == [user_id]  # Clerk is not asked about a user we never had
    assert create(client).status_code == 201  # the username is free again


def test_user_stays_when_clerk_cannot_be_reached(client, raw_db, monkeypatch):
    async def down(http, secret_key, user):
        raise httpx2.ConnectError("no route to host")

    monkeypatch.setattr(auth, "delete_clerk_user", down)
    user_id = create(client).json()["id"]
    assert client.delete(f"/users/{user_id}").status_code == 502
    assert stored(raw_db) is not None


def test_delete_skips_clerk_when_the_server_has_no_clerk_key(test_settings, raw_db, clerk_removed):
    settings = test_settings.model_copy(update={"clerk_secret_key": None})
    with TestClient(create_app(settings)) as c:
        user_id = create(c).json()["id"]
        assert c.delete(f"/users/{user_id}").status_code == 204
    assert stored(raw_db) is None and clerk_removed == []


def clerk_api_with(existing_users):
    """Clerk's Backend API with these users in it. Returns a client and the requests it got."""
    seen: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=existing_users if request.method == "GET" else {"deleted": True})

    return httpx2.AsyncClient(transport=httpx2.MockTransport(handle)), seen


@pytest.fixture
def real_delete(monkeypatch):
    """The real auth.delete_clerk_user, in place of this file's stand-in."""
    monkeypatch.undo()
    return auth.delete_clerk_user


def test_clerk_account_is_found_by_our_id_and_deleted(real_delete):
    user = {"_id": ObjectId(), "username": "sam"}
    http, seen = clerk_api_with([{"id": "user_old"}])
    asyncio.run(real_delete(http, "sk_test_fake", user))

    assert [(r.method, r.url.path) for r in seen] == [("GET", "/v1/users"), ("DELETE", "/v1/users/user_old")]
    assert seen[0].url.params["external_id"] == str(user["_id"])
    assert all(r.headers["authorization"] == "Bearer sk_test_fake" for r in seen)


def test_clerk_account_is_found_by_our_id_and_renamed(monkeypatch):
    monkeypatch.undo()  # the real auth.rename_clerk_user, in place of this file's stand-in
    user_id = str(ObjectId())
    http, seen = clerk_api_with([{"id": "user_old"}])
    asyncio.run(auth.rename_clerk_user(http, "sk_test_fake", user_id, "samuel"))

    assert [(r.method, r.url.path) for r in seen] == [("GET", "/v1/users"), ("PATCH", "/v1/users/user_old")]
    assert seen[0].url.params["external_id"] == user_id
    assert seen[1].content == b'{"username":"samuel"}'

    http, seen = clerk_api_with([])  # never logged in: no Clerk account to rename
    asyncio.run(auth.rename_clerk_user(http, "sk_test_fake", user_id, "samuel"))
    assert [r.method for r in seen] == ["GET"]


def test_user_who_never_logged_in_has_no_clerk_account_to_delete(real_delete):
    http, seen = clerk_api_with([])
    asyncio.run(real_delete(http, "sk_test_fake", {"_id": ObjectId()}))
    assert [r.method for r in seen] == ["GET"]


def test_a_refusal_from_clerk_is_raised(real_delete):
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(lambda request: httpx2.Response(401)))
    with pytest.raises(httpx2.HTTPStatusError):
        asyncio.run(real_delete(http, "sk_test_wrong", {"_id": ObjectId()}))
