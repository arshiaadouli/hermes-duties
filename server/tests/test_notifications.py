import pytest
from bson import ObjectId
from pymongo.errors import DuplicateKeyError, WriteError

from .conftest import API_KEY

NO_SUCH_ID = "0" * 24
TANK = {"name": "Tank Gauge", "slug": "tank-gauge"}
# A notification has to belong to an application, so a test that makes one makes this first.
DEPOT = {"name": "Depot", "slug": "depot"}
NOTIFICATION, USER, OTHER_USER = "a" * 24, "b" * 24, "c" * 24


def test_notification_users_takes_one_record_per_pair_with_read_and_write_only(client, raw_db):
    links = raw_db.notification_users  # client: the server makes the collection when it starts
    links.insert_one({"notificationId": NOTIFICATION, "userId": USER, "operations": ["read", "write"]})
    with pytest.raises(DuplicateKeyError):
        links.insert_one({"notificationId": NOTIFICATION, "userId": USER, "operations": ["read"]})
    for refused in (
        {"notificationId": NOTIFICATION, "userId": OTHER_USER, "operations": ["delete"]},  # not an operation
        {"notificationId": NOTIFICATION, "userId": OTHER_USER, "operations": "read"},  # not a list
        {"notificationId": ObjectId(NOTIFICATION), "userId": OTHER_USER, "operations": ["read"]},  # id not as text
        {"notificationId": NOTIFICATION},  # no user
        {"userId": OTHER_USER},  # no notification
    ):
        with pytest.raises(WriteError, match="failed validation"):
            links.insert_one(refused)
    assert links.count_documents({}) == 1
    # Only the two ids are compulsory: a record put in by hand without operations is a user who may do nothing there yet.
    by_hand = links.insert_one({"notificationId": NOTIFICATION, "userId": OTHER_USER}).inserted_id
    r = client.get(f"/notification_users/{by_hand}")
    link = {"id": str(by_hand), "notification_id": NOTIFICATION, "user_id": OTHER_USER, "operations": []}
    assert (r.status_code, r.json()) == (200, link)
    assert link in client.get("/notification_users").json()


def test_notification_user_is_created_read_changed_and_deleted(client, raw_db):
    application_id = client.post("/applications", json=DEPOT).json()["id"]
    notification_id = client.post("/notifications", json=TANK | {"application_id": application_id}).json()["id"]
    user_id = client.post("/users", json={"username": "sam"}).json()["id"]
    pair = {"notification_id": notification_id, "user_id": user_id}

    r = client.post("/notification_users", json=pair | {"operations": ["write", "read", "write"]})
    assert r.status_code == 201
    record = {"id": r.json()["id"], **pair, "operations": ["read", "write"]}  # each operation once
    assert r.json() == record
    stored = raw_db.notification_users.find_one()
    assert (stored["notificationId"], stored["userId"]) == (notification_id, user_id)  # the collection's own names
    assert client.get("/notification_users").json() == [record]
    assert client.get(f"/notification_users/{record['id']}").json() == record

    r = client.put(f"/notification_users/{record['id']}", json={"operations": ["read"]})
    assert (r.status_code, r.json()) == (200, record | {"operations": ["read"]})
    assert raw_db.notification_users.find_one()["operations"] == ["read"]

    r = client.delete(f"/notification_users/{record['id']}")
    assert (r.status_code, r.content) == (204, b"")
    assert client.get("/notification_users").json() == []


def test_notification_user_refusals(client, raw_db):
    application_id = client.post("/applications", json=DEPOT).json()["id"]
    notification_id = client.post("/notifications", json=TANK | {"application_id": application_id}).json()["id"]
    user_id = client.post("/users", json={"username": "sam"}).json()["id"]
    body = {"notification_id": notification_id, "user_id": user_id, "operations": ["read"]}
    for refused in (
        body | {"notification_id": NO_SUCH_ID},  # no such notification
        body | {"user_id": NO_SUCH_ID},  # no such user
        body | {"user_id": "not-an-id"},
        body | {"operations": ["delete"]},  # not an operation
        body | {"operations": None},  # left out is nothing yet, null is not a list
        {"notification_id": notification_id},  # no user
        {"user_id": user_id},  # no notification
    ):
        assert client.post("/notification_users", json=refused).status_code == 422
    assert raw_db.notification_users.count_documents({}) == 0

    record_id = client.post("/notification_users", json=body).json()["id"]
    assert client.post("/notification_users", json=body | {"operations": ["write"]}).status_code == 409  # one per pair
    assert client.put(f"/notification_users/{record_id}", json={"operations": ["delete"]}).status_code == 422
    assert client.put(f"/notification_users/{record_id}", json={}).status_code == 422
    assert raw_db.notification_users.find_one()["operations"] == ["read"]
    for method in (client.get, client.delete):
        assert method(f"/notification_users/{NO_SUCH_ID}").status_code == 404
        assert method("/notification_users/not-an-id").status_code == 422
    assert client.put(f"/notification_users/{NO_SUCH_ID}", json={"operations": []}).status_code == 404


def test_a_user_is_put_in_a_notification_with_the_two_ids_alone(client, raw_db):
    application_id = client.post("/applications", json=DEPOT).json()["id"]
    notification_id = client.post("/notifications", json=TANK | {"application_id": application_id}).json()["id"]
    user_id = client.post("/users", json={"username": "sam"}).json()["id"]
    pair = {"notification_id": notification_id, "user_id": user_id}

    r = client.post("/notification_users", json=pair)  # no operations: the user may do nothing there yet
    record = {"id": r.json()["id"], **pair, "operations": []}
    assert (r.status_code, r.json()) == (201, record)
    stored = raw_db.notification_users.find_one({}, {"_id": 0})
    assert stored == {"notificationId": notification_id, "userId": user_id, "operations": []}
    assert client.get("/notification_users").json() == [record]
    assert client.post("/notification_users", json=pair).status_code == 409  # still one record per pair
    # What they may do is given afterwards.
    r = client.put(f"/notification_users/{record['id']}", json={"operations": ["read"]})
    assert (r.status_code, r.json()) == (200, record | {"operations": ["read"]})


def test_notification_users_need_the_api_key(secured_client):
    assert secured_client.get("/notification_users").status_code == 401
    assert secured_client.post("/notification_users", json={}).status_code == 401
    for method in (secured_client.get, secured_client.put, secured_client.delete):
        assert method(f"/notification_users/{NO_SUCH_ID}").status_code == 401
    assert secured_client.get("/notification_users", headers={"X-API-Key": API_KEY}).status_code == 200


def test_create_then_update_a_notification(client, raw_db):
    application_id = client.post("/applications", json=DEPOT).json()["id"]
    r = client.post("/notifications", json=TANK | {"application_id": application_id})
    assert r.status_code == 201
    notification_id = r.json()["id"]
    # In no group yet; the application it belongs to comes with it.
    assert r.json() == {"id": notification_id, **TANK, "application_id": application_id, "group_ids": []}
    # The collection's own name for the application, and no other.
    assert raw_db.notifications.find_one() == {"_id": ObjectId(notification_id), **TANK, "applicationId": application_id}

    group_id = str(raw_db.groups.insert_one({"name": "Yard", "slug": "yard", "notificationIds": [notification_id]}).inserted_id)
    r = client.put(f"/notifications/{notification_id}", json={"name": "Tank Gauges"})
    assert r.status_code == 200
    # The slug and the application were left out, so kept; the groups it is in come with it.
    assert r.json() == {
        "id": notification_id, "name": "Tank Gauges", "slug": "tank-gauge",
        "application_id": application_id, "group_ids": [group_id],
    }
    assert client.get("/notifications").json() == [r.json()]


def test_a_notification_can_be_moved_to_another_application_but_not_to_an_unknown_one(client, raw_db):
    depot = client.post("/applications", json=DEPOT).json()["id"]
    shop = client.post("/applications", json={"name": "Shop", "slug": "shop"}).json()["id"]
    notification_id = client.post("/notifications", json=TANK | {"application_id": depot}).json()["id"]

    r = client.put(f"/notifications/{notification_id}", json={"application_id": shop})
    # The name and the slug were left out, so kept.
    assert (r.status_code, r.json()) == (200, {"id": notification_id, **TANK, "application_id": shop, "group_ids": []})
    moved = raw_db.notifications.find_one()
    assert moved["applicationId"] == shop

    # No such application, or not an id at all: refused, and not even the name sent with it is taken.
    r = client.put(f"/notifications/{notification_id}", json={"name": "Other", "application_id": NO_SUCH_ID})
    assert (r.status_code, r.json()["detail"]) == (422, f"No application with id {NO_SUCH_ID}")
    assert client.put(f"/notifications/{notification_id}", json={"application_id": "not-an-id"}).status_code == 422
    assert raw_db.notifications.find_one() == moved  # it stays where it was


def test_notification_refusals(client, raw_db):
    application_id = client.post("/applications", json=DEPOT).json()["id"]
    tank = TANK | {"application_id": application_id}
    for refused in (
        {"name": "Tank Gauge", "application_id": application_id},  # no slug
        tank | {"slug": "tank gauge"},
        TANK,  # no application
        TANK | {"application_id": "not-an-id"},
    ):
        assert client.post("/notifications", json=refused).status_code == 422
    r = client.post("/notifications", json=TANK | {"application_id": NO_SUCH_ID})  # no such application
    assert (r.status_code, r.json()["detail"]) == (422, f"No application with id {NO_SUCH_ID}")
    assert raw_db.notifications.count_documents({}) == 0

    notification_id = client.post("/notifications", json=tank).json()["id"]
    assert client.put(f"/notifications/{notification_id}", json={}).status_code == 422  # nothing to change
    assert client.put(f"/notifications/{notification_id}", json={"slug": "tank gauge"}).status_code == 422
    assert client.put(f"/notifications/{NO_SUCH_ID}", json={"name": "x"}).status_code == 404
    assert client.put("/notifications/not-an-id", json={"name": "x"}).status_code == 422
    assert raw_db.notifications.find_one()["slug"] == "tank-gauge"


@pytest.mark.parametrize("kept_as", [str, ObjectId])  # a group keeps the id as text; one typed in as an ObjectId counts too
def test_delete_removes_a_notification_and_takes_it_out_of_its_groups(client, raw_db, kept_as):
    application_id = client.post("/applications", json=DEPOT).json()["id"]
    notification_id = client.post("/notifications", json=TANK | {"application_id": application_id}).json()["id"]
    group = raw_db.groups.insert_one({"name": "Yard", "slug": "yard", "notificationIds": [kept_as(notification_id), "another"]})
    # Typed in by hand as the one id, not a list: there is no list to take the id out of, and no reason to fail.
    by_hand = raw_db.groups.insert_one({"name": "Shop", "slug": "shop", "notificationIds": notification_id})
    raw_db.notification_users.insert_one({"notificationId": notification_id, "userId": USER, "operations": ["read"]})
    r = client.delete(f"/notifications/{notification_id}")
    assert (r.status_code, r.content) == (204, b"")
    assert client.get("/notifications").json() == []
    assert raw_db.notification_users.count_documents({}) == 0  # what users could do in it goes with it
    assert raw_db.groups.find_one(group.inserted_id)["notificationIds"] == ["another"]
    assert raw_db.groups.find_one(by_hand.inserted_id)["notificationIds"] == notification_id
    assert client.delete(f"/notifications/{notification_id}").status_code == 404  # already gone
    assert client.delete("/notifications/not-an-id").status_code == 422


def test_delete_leaves_the_messages_sent_about_a_notification_as_they_are(client):
    application_id = client.post("/applications", json=DEPOT).json()["id"]
    notification_id = client.post("/notifications", json=TANK | {"application_id": application_id}).json()["id"]
    client.post("/messages", json={"title": "Low level", "notification_id": notification_id})
    sent = client.get("/messages").json()
    assert [m["notification_id"] for m in sent] == [notification_id]
    assert client.delete(f"/notifications/{notification_id}").status_code == 204
    assert client.get("/messages").json() == sent  # the record of what was sent: it still names the notification


def test_changing_notifications_needs_the_api_key(secured_client, raw_db):
    # Put in by hand: making an application needs the key too.
    application_id = str(raw_db.applications.insert_one({"name": "Depot", "slug": "depot"}).inserted_id)
    tank = TANK | {"application_id": application_id}
    assert secured_client.post("/notifications", json=tank).status_code == 401
    assert secured_client.put(f"/notifications/{NO_SUCH_ID}", json={"name": "x"}).status_code == 401
    assert secured_client.delete(f"/notifications/{NO_SUCH_ID}").status_code == 401
    assert secured_client.post("/notifications", json=tank, headers={"X-API-Key": API_KEY}).status_code == 201


def test_list_has_every_notification_by_name_without_the_api_key(secured_client, raw_db):
    assert secured_client.get("/notifications").json() == []
    raw_db.notifications.insert_many([{"name": "Tank Gauge", "slug": "tank-gauge"}, {"name": "ANPR Gate", "slug": "anpr-gate"}])
    r = secured_client.get("/notifications")  # no X-API-Key: the app has none
    assert r.status_code == 200
    assert [(n["name"], n["slug"]) for n in r.json()] == [("ANPR Gate", "anpr-gate"), ("Tank Gauge", "tank-gauge")]
    assert all(isinstance(n["id"], str) and "_id" not in n for n in r.json())


def test_one_notification_is_read_as_the_list_has_it_without_the_api_key(secured_client, raw_db):
    depot = raw_db.applications.insert_one({"name": "Depot", "slug": "depot"}).inserted_id
    tank, gate = (
        str(raw_db.notifications.insert_one(doc).inserted_id)
        for doc in (
            TANK | {"applicationId": str(depot)},
            # Its application's id kept as an ObjectId, as a record put in by hand may have it.
            {"name": "ANPR Gate", "slug": "anpr-gate", "applicationId": depot},
        )
    )
    both_groups = [
        str(raw_db.groups.insert_one({"name": name, "slug": name.lower(), "notificationIds": [tank]}).inserted_id)
        for name in ("Gate", "Yard")
    ]

    read = lambda notification_id: secured_client.get(f"/notifications/{notification_id}")  # no X-API-Key
    r = read(tank)
    assert (r.status_code, r.json()) == (200, {"id": tank, **TANK, "application_id": str(depot), "group_ids": both_groups})
    # In no group. The application's id comes as text however the record keeps it.
    assert read(gate).json() == {
        "id": gate, "name": "ANPR Gate", "slug": "anpr-gate", "application_id": str(depot), "group_ids": [],
    }
    assert secured_client.get("/notifications").json() == [read(gate).json(), read(tank).json()]  # the list has the same records

    r = read(NO_SUCH_ID)
    assert (r.status_code, r.json()["detail"]) == (404, f"No notification with id {NO_SUCH_ID}")
    for not_an_id in ("not-an-id", "0" * 23, "g" * 24):  # an id is 24 hex characters
        assert read(not_an_id).status_code == 422


def test_a_group_lists_its_notifications_and_a_notification_can_be_in_many_groups(client, raw_db):
    depot = raw_db.applications.insert_one({"name": "Depot", "slug": "depot"}).inserted_id
    tank, gate, board = (
        str(raw_db.notifications.insert_one(doc).inserted_id)
        for doc in (
            {"name": "Tank Gauge", "slug": "tank-gauge", "applicationId": str(depot)},
            # Its application's id kept as an ObjectId, as a record put in by hand may have it.
            {"name": "ANPR Gate", "slug": "anpr-gate", "applicationId": depot},
            # groupId is no longer read. No applicationId: a record from before notifications belonged to one.
            {"name": "Price Board", "slug": "price-board", "groupId": "left-over"},
        )
    )
    gate_group = str(raw_db.groups.insert_one({"name": "Gate", "slug": "gate", "notificationIds": [tank, gate]}).inserted_id)
    # applicationIds: the list's name before applications were renamed notifications. It is no longer read.
    yard = {"name": "Yard", "slug": "yard", "notificationIds": [tank], "applicationIds": [gate, board]}
    yard_group = str(raw_db.groups.insert_one(yard).inserted_id)

    in_group = lambda group_id: [n["name"] for n in client.get(f"/groups/{group_id}/notifications").json()]
    assert in_group(gate_group) == ["ANPR Gate", "Tank Gauge"]
    assert in_group(yard_group) == ["Tank Gauge"]
    assert in_group("no-such-group") == []

    listed = {n["id"]: n for n in client.get("/notifications").json()}
    assert listed[tank]["group_ids"] == [gate_group, yard_group]
    assert listed[gate]["group_ids"] == [gate_group]
    # The application's id comes as text however the record keeps it, and null when the record has none.
    assert listed[tank]["application_id"] == listed[gate]["application_id"] == str(depot)
    assert listed[board] == {
        "id": board, "name": "Price Board", "slug": "price-board", "application_id": None, "group_ids": [],
    }
    assert client.get(f"/groups/{yard_group}/notifications").json() == [listed[tank]]  # a group's list has the same form

    # The group's own record shows which notifications it connects to.
    assert {g["name"]: g["notificationIds"] for g in client.get("/groups").json()} == {"Gate": [tank, gate], "Yard": [tank]}


def test_a_groups_list_typed_in_as_anything_but_a_list_reads_as_no_notifications(client, raw_db):
    tank = str(raw_db.notifications.insert_one(dict(TANK)).inserted_id)
    # By hand: a number, the one id as text, nothing, a sub-record. Any of them once failed every list below, for every group.
    groups = [
        str(raw_db.groups.insert_one({"name": f"Group {i}", "slug": f"g{i}", "notificationIds": typed}).inserted_id)
        for i, typed in enumerate((5, tank, None, {"id": tank}))
    ]
    member = raw_db.users.insert_one({"username": "sam", "groupIds": groups}).inserted_id

    r = client.get("/notifications")
    assert (r.status_code, [n["group_ids"] for n in r.json()]) == (200, [[]])
    assert client.get(f"/notifications/{tank}").status_code == 200
    for group_id in groups:
        r = client.get(f"/groups/{group_id}/notifications")
        assert (r.status_code, r.json()) == (200, []), group_id
    r = client.get("/groups/notifications", params={"group_ids": groups})
    assert (r.status_code, r.json()) == (200, [])
    # What the app gets at sign-in is built from the same lists.
    r = client.get(f"/users/{member}/detail")
    assert (r.status_code, [g["notifications"] for g in r.json()["groups"]]) == (200, [[], [], [], []])


def test_an_id_a_group_lists_in_capitals_is_no_notifications_on_any_list(client, raw_db):
    tank = raw_db.notifications.insert_one(dict(TANK) | {"_id": ObjectId("ab" * 12)}).inserted_id
    group = str(raw_db.groups.insert_one({"name": "Yard", "slug": "yard", "notificationIds": [str(tank).upper()]}).inserted_id)
    assert client.get(f"/groups/{group}/notifications").json() == []
    # This list once answered it all the same, as a notification of no group.
    assert client.get("/groups/notifications", params={"group_ids": [group]}).json() == []


def test_a_group_lists_its_notifications_without_the_api_key_and_none_when_there_is_no_such_group(secured_client, raw_db):
    tank = str(raw_db.notifications.insert_one(dict(TANK)).inserted_id)  # a copy: insert_one adds _id to what it is given
    yard_group = str(raw_db.groups.insert_one({"name": "Yard", "slug": "yard", "notificationIds": [tank]}).inserted_id)
    in_group = lambda group_id: secured_client.get(f"/groups/{group_id}/notifications")  # no X-API-Key
    r = in_group(yard_group)
    assert (r.status_code, r.json()) == (200, [{"id": tank, **TANK, "application_id": None, "group_ids": [yard_group]}])
    r = in_group(NO_SUCH_ID)  # an empty list, not 404
    assert (r.status_code, r.json()) == (200, [])


def test_search_has_the_notifications_of_any_of_the_groups_once(secured_client, raw_db):
    tank, gate, board = (
        str(raw_db.notifications.insert_one({"name": name, "slug": "x"}).inserted_id)
        for name in ("Tank Gauge", "ANPR Gate", "Price Board")
    )
    # One id kept as an ObjectId, as a record put in by hand may have it.
    gate_group = str(raw_db.groups.insert_one({"name": "Gate", "slug": "gate", "notificationIds": [tank, ObjectId(gate)]}).inserted_id)
    yard_group = str(raw_db.groups.insert_one({"name": "Yard", "slug": "yard", "notificationIds": [tank]}).inserted_id)
    raw_db.groups.insert_one({"name": "Shop", "slug": "shop", "notificationIds": [board]})  # not asked for
    # A group from before applications were renamed notifications: its applicationIds list is no longer read.
    old_group = str(raw_db.groups.insert_one({"name": "Old", "slug": "old", "applicationIds": [board]}).inserted_id)

    search = lambda *group_ids: secured_client.get("/groups/notifications", params={"group_ids": group_ids})  # no X-API-Key
    r = search(gate_group, yard_group, old_group, NO_SUCH_ID)
    assert (r.status_code, [n["name"] for n in r.json()]) == (200, ["ANPR Gate", "Tank Gauge"])  # each once, by name
    assert r.json()[1] == {
        "id": tank, "name": "Tank Gauge", "slug": "x", "application_id": None, "group_ids": [gate_group, yard_group],
    }
    assert [n["name"] for n in search(yard_group).json()] == ["Tank Gauge"]
    assert search(old_group).json() == []
    assert search(NO_SUCH_ID).json() == []
    assert secured_client.get("/groups/notifications").status_code == 422  # no group named
