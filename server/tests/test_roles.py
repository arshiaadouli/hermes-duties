import pytest
from bson import ObjectId
from pymongo.errors import WriteError

from .conftest import API_KEY

NO_SUCH_ID = "0" * 24
GROUP = "a" * 24


def new_group(client, slug="gate", **kwargs):
    """Makes a group and answers its id: a role has to be in one."""
    return client.post("/groups", json={"name": slug, "slug": slug}, **kwargs).json()["id"]


def create(client, slug, group_id, **kwargs):
    return client.post("/roles", json={"slug": slug, "group_id": group_id}, **kwargs)


def test_roles_needs_a_slug_but_no_group_id_and_takes_each_only_as_text(client, raw_db):
    roles = raw_db.roles  # client: the server makes the collection when it starts
    for refused in (
        {"groupId": GROUP},  # no slug
        {"slug": None, "groupId": GROUP},  # slug not text: null is not the empty slug
        {"slug": "admin", "groupId": ObjectId(GROUP)},  # id not as text
        {"slug": "admin", "groupId": None},  # nor null: a role with no group has no groupId at all
    ):
        with pytest.raises(WriteError, match="failed validation"):
            roles.insert_one(refused)
    assert roles.count_documents({}) == 0
    roles.insert_one({"slug": "admin"})  # no groupId: only POST /roles insists on a group
    roles.insert_one({"slug": "", "groupId": GROUP})  # the empty slug is text
    assert roles.count_documents({}) == 2


def test_role_is_created_listed_changed_and_deleted(client, raw_db):
    group_id = new_group(client)
    r = create(client, "admin", group_id)
    assert r.status_code == 201
    role = {"id": r.json()["id"], "slug": "admin", "group_id": group_id}
    assert r.json() == role
    # The collection's own name for the group, whose id it keeps as text.
    assert raw_db.roles.find_one() == {"_id": ObjectId(role["id"]), "slug": "admin", "groupId": group_id}
    assert client.get("/roles").json() == [role]

    r = client.put(f"/roles/{role['id']}", json={"slug": "Night-shift_2"})  # every kind of character a slug may have
    assert (r.status_code, r.json()) == (200, role | {"slug": "Night-shift_2"})  # the group was left out, so kept
    assert client.get("/roles").json() == [r.json()]

    r = client.delete(f"/roles/{role['id']}")
    assert (r.status_code, r.content) == (204, b"")
    assert client.get("/roles").json() == []
    assert client.delete(f"/roles/{role['id']}").status_code == 404  # already gone
    assert client.delete("/roles/not-an-id").status_code == 422


def test_one_role_is_read_by_id(client):
    group_id = new_group(client)
    role_id = create(client, "admin", group_id).json()["id"]
    create(client, "user", group_id)
    r = client.get(f"/roles/{role_id}")
    assert (r.status_code, r.json()) == (200, {"id": role_id, "slug": "admin", "group_id": group_id})
    r = client.get(f"/roles/{NO_SUCH_ID}")
    assert (r.status_code, r.json()) == (404, {"detail": f"No role with id {NO_SUCH_ID}"})
    assert client.get("/roles/not-an-id").status_code == 422


def test_a_role_put_in_by_hand_with_no_group_is_answered_with_group_id_null(client, raw_db):
    role_id = str(raw_db.roles.insert_one({"slug": "admin"}).inserted_id)
    role = {"id": role_id, "slug": "admin", "group_id": None}
    r = client.get(f"/roles/{role_id}")
    assert (r.status_code, r.json()) == (200, role)
    assert client.get("/roles").json() == [role]  # the list has it the same way

    # The collection lets it start without a group so that it can get one afterwards.
    group_id = new_group(client)
    r = client.put(f"/roles/{role_id}", json={"group_id": group_id})
    assert (r.status_code, r.json()) == (200, role | {"group_id": group_id})


def test_an_empty_slug_is_taken_on_create_and_stored_by_an_update(client, raw_db):
    group_id = new_group(client)
    r = create(client, "", group_id)
    assert (r.status_code, r.json()["slug"]) == (201, "")
    assert raw_db.roles.find_one()["slug"] == ""

    role_id = create(client, "admin", group_id).json()["id"]
    r = client.put(f"/roles/{role_id}", json={"slug": ""})  # empty is a value, not a field left out
    assert (r.status_code, r.json()) == (200, {"id": role_id, "slug": "", "group_id": group_id})
    assert raw_db.roles.find_one({"_id": ObjectId(role_id)})["slug"] == ""


def test_create_role_refusals(client, raw_db):
    group_id = new_group(client)
    for refused in (
        {"slug": "admin"},  # no group
        {"slug": "admin", "group_id": None},  # nor a null one
        {"group_id": group_id},  # no slug: it may be empty, but not left out
        {"slug": None, "group_id": group_id},  # null is not the empty slug
        {"slug": "night shift", "group_id": group_id},  # letters, digits, - and _ only
        {"slug": "x" * 65, "group_id": group_id},  # one character too many
    ):
        assert client.post("/roles", json=refused).status_code == 422
    r = create(client, "admin", NO_SUCH_ID)
    assert r.status_code == 422 and "No group" in r.json()["detail"]
    assert raw_db.roles.count_documents({}) == 0
    assert create(client, "x" * 64, group_id).status_code == 201  # the longest a slug may be


def test_update_role_refusals(client, raw_db):
    group_id = new_group(client)
    role_id = create(client, "admin", group_id).json()["id"]
    assert client.put(f"/roles/{role_id}", json={}).status_code == 422  # nothing to change
    assert client.put(f"/roles/{role_id}", json={"slug": "night shift"}).status_code == 422
    # The good slug of a refused body is not stored either.
    r = client.put(f"/roles/{role_id}", json={"slug": "boss", "group_id": NO_SUCH_ID})
    assert r.status_code == 422 and "No group" in r.json()["detail"]
    assert client.put(f"/roles/{NO_SUCH_ID}", json={"slug": "x"}).status_code == 404
    assert client.put("/roles/not-an-id", json={"slug": "x"}).status_code == 422
    # Nothing was changed, and an update never makes a role.
    assert list(raw_db.roles.find()) == [{"_id": ObjectId(role_id), "slug": "admin", "groupId": group_id}]


def test_a_group_can_have_several_roles_and_the_list_goes_by_group_then_slug(client):
    assert client.get("/roles").json() == []
    # "By group" is by the group's id, so the two groups are named in the order of their ids.
    first, second = sorted([new_group(client, "gate"), new_group(client, "yard")])
    for slug, group_id in (("user", second), ("owner", first), ("", second), ("admin", first), ("admin", second)):
        assert create(client, slug, group_id).status_code == 201
    assert [(role["group_id"], role["slug"]) for role in client.get("/roles").json()] == [
        (first, "admin"), (first, "owner"), (second, ""), (second, "admin"), (second, "user"),
    ]


def test_update_moves_a_role_to_another_group(client, raw_db):
    old, new = new_group(client, "gate"), new_group(client, "yard")
    role_id = create(client, "admin", old).json()["id"]
    r = client.put(f"/roles/{role_id}", json={"group_id": new})
    # The slug was left out, so kept. A role is in one group: the new one takes the place of the old.
    assert (r.status_code, r.json()) == (200, {"id": role_id, "slug": "admin", "group_id": new})
    assert raw_db.roles.find_one() == {"_id": ObjectId(role_id), "slug": "admin", "groupId": new}


def test_a_role_given_to_two_users_is_one_record_that_both_point_at(client, raw_db):
    role_id = create(client, "admin", new_group(client)).json()["id"]
    sam, amy = (client.post("/users", json={"username": username}).json()["id"] for username in ("sam", "amy"))
    for user_id in (sam, amy):
        r = client.put(f"/users/{user_id}", json={"role_id": role_id})
        assert (r.status_code, r.json()["role_id"]) == (200, role_id)
    assert [user["roleId"] for user in raw_db.users.find()] == [role_id, role_id]  # the role's id, as text
    assert raw_db.roles.count_documents({}) == 1  # giving a role makes no copy of it

    # One record: a new slug on it is the role of both at once.
    assert client.put(f"/roles/{role_id}", json={"slug": "supervisor"}).status_code == 200
    assert [client.get(f"/users/{user_id}/detail").json()["role"] for user_id in (sam, amy)] == ["supervisor"] * 2
    r = client.delete(f"/roles/{role_id}")
    assert r.status_code == 409 and "2 user" in r.json()["detail"]  # and it can't go while both have it


# A user keeps their role's id as text; one put in by hand may have it as an ObjectId.
@pytest.mark.parametrize("kept_as", [str, ObjectId])
def test_delete_refuses_a_role_that_a_user_still_has(client, raw_db, kept_as):
    group_id = new_group(client)
    old = create(client, "admin", group_id).json()["id"]
    new = create(client, "user", group_id).json()["id"]
    user_id = raw_db.users.insert_one({"username": "sam", "roleId": kept_as(old)}).inserted_id

    r = client.delete(f"/roles/{old}")
    assert (r.status_code, r.json()) == (
        409, {"detail": "1 user(s) still have this role: give them another role, or none, first"},
    )
    assert raw_db.roles.count_documents({}) == 2  # nothing was deleted

    # Give the user the other role, then the old one goes and the new one is the one refused.
    assert client.put(f"/users/{user_id}", json={"role_id": new}).status_code == 200
    assert client.delete(f"/roles/{old}").status_code == 204
    assert client.delete(f"/roles/{new}").status_code == 409
    raw_db.users.delete_many({})  # nobody has it now, so that one goes too
    assert client.delete(f"/roles/{new}").status_code == 204
    assert raw_db.roles.count_documents({}) == 0


def test_delete_removes_a_role_once_its_user_is_given_none(client, raw_db):
    role_id = create(client, "admin", new_group(client)).json()["id"]
    user_id = client.post("/users", json={"username": "sam"}).json()["id"]
    assert client.put(f"/users/{user_id}", json={"role_id": role_id}).status_code == 200
    assert client.delete(f"/roles/{role_id}").status_code == 409

    r = client.put(f"/users/{user_id}", json={"role_id": None})  # null takes the role away
    assert (r.status_code, r.json()["role_id"]) == (200, None)
    r = client.delete(f"/roles/{role_id}")
    assert (r.status_code, r.content) == (204, b"")
    assert (raw_db.roles.count_documents({}), raw_db.users.count_documents({})) == (0, 1)  # the user stayed


def test_roles_need_the_api_key(secured_client):
    key = {"X-API-Key": API_KEY}
    group_id = new_group(secured_client, headers=key)
    # A body and a role that are good, so only the missing key is in the way.
    assert create(secured_client, "admin", group_id).status_code == 401
    r = create(secured_client, "admin", group_id, headers=key)
    assert r.status_code == 201
    role_id = r.json()["id"]
    assert secured_client.get("/roles").status_code == 401
    assert secured_client.get(f"/roles/{role_id}").status_code == 401
    assert secured_client.put(f"/roles/{role_id}", json={"slug": "x"}).status_code == 401
    assert secured_client.delete(f"/roles/{role_id}").status_code == 401

    assert secured_client.get("/roles", headers=key).json() == [r.json()]  # the calls without the key changed nothing
    assert secured_client.get(f"/roles/{role_id}", headers=key).status_code == 200
    assert secured_client.put(f"/roles/{role_id}", json={"slug": "x"}, headers=key).status_code == 200
    assert secured_client.delete(f"/roles/{role_id}", headers=key).status_code == 204


def test_a_role_typed_in_with_a_number_as_its_slug_is_read_as_text(client, raw_db):
    # Only a roles collection made by hand, without the server's rules, takes such a record: one once failed every answer about a user.
    role_id = str(raw_db.roles.insert_one({"slug": 7}, bypass_document_validation=True).inserted_id)
    raw_db.users.insert_one({"username": "sam", "roleId": role_id})
    assert client.get("/roles").json() == [{"id": role_id, "slug": "7", "group_id": None}]
    r = client.get("/users")
    assert (r.status_code, [user["role"] for user in r.json()]) == (200, ["7"])
