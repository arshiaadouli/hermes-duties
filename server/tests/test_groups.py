import pytest
from bson import ObjectId

from .conftest import API_KEY, register

DEVICE = "device-aaaa-0001"
NO_SUCH_ID = "0" * 24


def create(client, name="Gate cameras", slug="gate", **kwargs):
    return client.post("/groups", json={"name": name, "slug": slug}, **kwargs)


def test_create_then_update_a_group(client, raw_db):
    r = create(client)
    assert r.status_code == 201
    group_id = r.json()["id"]
    assert r.json() == {"id": group_id, "name": "Gate cameras", "slug": "gate"}
    assert raw_db.groups.find_one({"_id": ObjectId(group_id)})["slug"] == "gate"

    r = client.put(f"/groups/{group_id}", json={"name": "Gate"})
    assert r.status_code == 200
    assert r.json() == {"id": group_id, "name": "Gate", "slug": "gate"}  # the slug was left out, so kept


def test_a_device_can_be_put_in_a_group_made_here(client):
    group_id = create(client).json()["id"]
    register(client, DEVICE)
    r = client.put(f"/devices/{DEVICE}/group", json={"group_id": group_id})
    assert r.json()["group"] == {"id": group_id, "name": "Gate cameras", "slug": "gate"}


@pytest.mark.parametrize(
    "body",
    [{}, {"name": "x"}, {"slug": "x"}, {"name": "", "slug": "x"}, {"name": "x", "slug": "has space"}],
)
def test_create_group_validation(client, raw_db, body):
    assert client.post("/groups", json=body).status_code == 422
    assert raw_db.groups.count_documents({}) == 0


def test_update_group_refusals(client, raw_db):
    group_id = create(client).json()["id"]
    assert client.put(f"/groups/{group_id}", json={}).status_code == 422  # nothing to change
    assert client.put(f"/groups/{group_id}", json={"slug": "has space"}).status_code == 422
    assert client.put(f"/groups/{NO_SUCH_ID}", json={"name": "x"}).status_code == 404
    assert client.put("/groups/not-an-id", json={"name": "x"}).status_code == 422
    assert raw_db.groups.count_documents({}) == 1  # an update never makes a group


def test_a_group_is_connected_to_notifications_when_it_is_made_and_when_it_is_changed(client, raw_db):
    tank, gate = (
        str(raw_db.notifications.insert_one({"name": name, "slug": "x"}).inserted_id) for name in ("Tank Gauge", "ANPR Gate")
    )
    r = client.post("/groups", json={"name": "Yard", "slug": "yard", "notification_ids": [tank, gate, tank]})
    one = f"/groups/{r.json()['id']}"
    # Each notification once, in the order sent, under the name the record keeps the list by.
    yard = {"id": r.json()["id"], "name": "Yard", "slug": "yard", "notificationIds": [tank, gate]}
    assert (r.status_code, r.json()) == (201, yard)
    assert raw_db.groups.find_one()["notificationIds"] == [tank, gate]  # kept as text
    # So the group lists them, and each of them names the group.
    listed = client.get(f"{one}/notifications").json()
    assert [(n["name"], n["group_ids"]) for n in listed] == [("ANPR Gate", [yard["id"]]), ("Tank Gauge", [yard["id"]])]

    for sent, stored in (
        ({"name": "Yard 2"}, [tank, gate]),  # left out: the list is kept
        ({"notification_ids": [gate]}, [gate]),  # sent: it replaces the whole list
        ({"notificationIds": [tank, tank]}, [tank]),  # the name the answer has it by is taken too
        ({"notification_ids": []}, []),  # connected to none
        ({"notification_ids": None, "slug": "yard-2"}, []),  # null is no list: kept
    ):
        r = client.put(one, json=sent)
        assert (r.status_code, r.json()["notificationIds"]) == (200, stored), sent
        assert raw_db.groups.find_one()["notificationIds"] == stored, sent
    assert client.get(one).json() == {"id": yard["id"], "name": "Yard 2", "slug": "yard-2", "notificationIds": []}

    # Only a group has the list: sent with an application it is ignored, like any field an application doesn't have.
    r = client.post("/applications", json={"name": "Depot", "slug": "depot", "notification_ids": [tank]})
    assert (r.status_code, r.json()) == (201, {"id": r.json()["id"], "name": "Depot", "slug": "depot"})
    assert raw_db.applications.find_one({}, {"_id": 0}) == {"name": "Depot", "slug": "depot"}  # under no name at all


def test_a_group_is_not_connected_to_what_is_no_notification(client, raw_db):
    tank = str(raw_db.notifications.insert_one({"name": "Tank Gauge", "slug": "x"}).inserted_id)
    one = f"/groups/{create(client).json()['id']}"
    assert client.put(one, json={"notification_ids": [tank]}).status_code == 200
    for refused in (
        {"notification_ids": [NO_SUCH_ID]},  # no such notification
        {"notification_ids": ["tank-gauge"]},  # a slug is no id
        {"notification_ids": tank},  # not a list
        {"notification_ids": [ObjectId().binary.hex()] * 501},  # more than a group can hold
        {"name": "Changed", "notification_ids": [tank, NO_SUCH_ID]},  # one unknown id refuses the whole change
    ):
        assert client.put(one, json=refused).status_code == 422, refused
        r = client.post("/groups", json={"name": "Shop", "slug": "shop"} | refused)
        assert r.status_code == 422, refused
    # The answer names every id that is no notification's.
    r = client.put(one, json={"notification_ids": [NO_SUCH_ID, tank, "1" * 24]})
    assert (r.status_code, r.json()) == (422, {"detail": f"No notification with id {NO_SUCH_ID}, {'1' * 24}"})
    # Nothing of a refused body was stored, and no group was made.
    assert [(g["name"], g["notificationIds"]) for g in client.get("/groups").json()] == [("Gate cameras", [tank])]


def test_groups_need_the_api_key(secured_client):
    assert create(secured_client).status_code == 401
    assert secured_client.put(f"/groups/{NO_SUCH_ID}", json={"name": "x"}).status_code == 401
    r = create(secured_client, headers={"X-API-Key": API_KEY})
    assert r.status_code == 201
    one_group = f"/groups/{r.json()['id']}"
    assert secured_client.get("/groups").status_code == 401
    assert secured_client.get(one_group).status_code == 401
    assert secured_client.delete(f"/groups/{NO_SUCH_ID}").status_code == 401
    assert secured_client.get("/groups", headers={"X-API-Key": API_KEY}).status_code == 200
    assert secured_client.get(one_group, headers={"X-API-Key": API_KEY}).status_code == 200


def test_list_has_every_group_by_name(client):
    assert client.get("/groups").json() == []
    yard = create(client, "Yard", "yard").json()
    gate = create(client, "Gate", "gate").json()
    assert client.get("/groups").json() == [gate, yard]


def test_one_group_is_read_as_the_list_has_it(client):
    yard = create(client, "Yard", "yard").json()
    gate = create(client, "Gate", "gate").json()

    r = client.get(f"/groups/{yard['id']}")
    assert (r.status_code, r.json()) == (200, {"id": yard["id"], "name": "Yard", "slug": "yard"})
    one_by_one = [client.get(f"/groups/{group['id']}").json() for group in (gate, yard)]
    assert one_by_one == client.get("/groups").json()  # the list has the same records

    r = client.get(f"/groups/{NO_SUCH_ID}")
    assert (r.status_code, r.json()) == (404, {"detail": f"No group with id {NO_SUCH_ID}"})
    for not_an_id in ("not-an-id", "0" * 23, "g" * 24):  # an id is 24 hex characters
        assert client.get(f"/groups/{not_an_id}").status_code == 422, not_an_id


def test_ids_kept_as_objectids_are_answered_as_text_and_a_stored_id_field_is_left_out(client, raw_db):
    tank, gate, sam = "a" * 24, "b" * 24, "c" * 24
    # As a record put in by hand may be: ids kept as ObjectIds, in a list and in a sub-record, and a field
    # named id that is not the record's id.
    by_hand = {"notificationIds": [tank, ObjectId(gate)], "madeBy": {"userId": ObjectId(sam)}, "id": "typed-in"}
    group_id = str(raw_db.groups.insert_one({"name": "Gate", "slug": "gate", **by_hand}).inserted_id)
    group = {"id": group_id, "name": "Gate", "slug": "gate", "notificationIds": [tank, gate], "madeBy": {"userId": sam}}

    r = client.get("/groups")
    assert (r.status_code, r.json()) == (200, [group])
    r = client.get(f"/groups/{group_id}")
    assert (r.status_code, r.json()) == (200, group)


def test_the_two_searches_by_group_are_not_taken_for_a_group_id(client):
    group_id = create(client).json()["id"]
    for path in ("/groups/notifications", "/groups/users"):
        r = client.get(path, params={"group_ids": group_id})
        assert (r.status_code, r.json()) == (200, []), path
        r = client.get(path)
        # What is refused is the missing group_ids: taken for a group's id, the word in the path would be.
        assert (r.status_code, r.json()["detail"][0]["loc"]) == (422, ["query", "group_ids"]), path


def test_delete_removes_an_empty_group(client, raw_db):
    group_id = create(client).json()["id"]
    r = client.delete(f"/groups/{group_id}")
    assert (r.status_code, r.content) == (204, b"")
    assert raw_db.groups.count_documents({}) == 0
    assert client.delete(f"/groups/{group_id}").status_code == 404  # already gone
    assert client.delete("/groups/not-an-id").status_code == 422


def test_delete_refuses_a_group_that_still_has_devices(client, raw_db):
    old = create(client, "Gate", "gate").json()["id"]
    new = create(client, "Yard", "yard").json()["id"]
    register(client, DEVICE)
    client.put(f"/devices/{DEVICE}/group", json={"group_id": old})

    r = client.delete(f"/groups/{old}")
    assert r.status_code == 409 and "1 device" in r.json()["detail"]
    assert raw_db.groups.count_documents({}) == 2  # nothing was deleted

    client.put(f"/devices/{DEVICE}/group", json={"group_id": new})  # move it out, then it goes
    assert client.delete(f"/groups/{old}").status_code == 204


# groupId: a record from before a user could be in many groups.
@pytest.mark.parametrize("membership", [lambda group_id: {"groupIds": ["other", group_id]}, lambda group_id: {"groupId": group_id}])
def test_delete_refuses_a_group_that_still_has_users(client, raw_db, membership):
    group_id = create(client).json()["id"]
    raw_db.users.insert_one({"username": "sam", **membership(group_id)})

    r = client.delete(f"/groups/{group_id}")
    assert r.status_code == 409 and "1 user" in r.json()["detail"]
    assert raw_db.groups.count_documents({}) == 1  # nothing was deleted

    raw_db.users.delete_many({})
    assert client.delete(f"/groups/{group_id}").status_code == 204


def test_delete_refuses_a_group_that_still_has_roles(client, raw_db):
    group_id = create(client).json()["id"]
    role_id = client.post("/roles", json={"slug": "admin", "group_id": group_id}).json()["id"]

    r = client.delete(f"/groups/{group_id}")
    assert r.status_code == 409 and "1 role" in r.json()["detail"]
    assert (raw_db.groups.count_documents({}), raw_db.roles.count_documents({})) == (1, 1)  # nothing was deleted

    client.delete(f"/roles/{role_id}")  # delete the role, then the group goes
    assert client.delete(f"/groups/{group_id}").status_code == 204


def test_delete_removes_a_group_once_its_role_is_moved_to_another(client):
    old = create(client, "Gate", "gate").json()["id"]
    new = create(client, "Yard", "yard").json()["id"]
    role_id = client.post("/roles", json={"slug": "admin", "group_id": old}).json()["id"]
    assert client.delete(f"/groups/{old}").status_code == 409

    client.put(f"/roles/{role_id}", json={"group_id": new})  # move it out, then the old group goes
    assert client.delete(f"/groups/{old}").status_code == 204
    assert client.delete(f"/groups/{new}").status_code == 409  # the role is in that one now
