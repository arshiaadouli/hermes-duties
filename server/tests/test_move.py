"""move_old_data.py: a database from before notifications and roles, moved to the shape the server reads now."""

from datetime import datetime, timezone

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient
from pymongo import ASCENDING
from pymongo.errors import DuplicateKeyError, WriteError

from app.main import create_app
from app.push import Pusher
from move_old_data import move

TANK, GATE, YARD, SHOP, OFFICE = (str(ObjectId()) for _ in range(5))
OWNER, ADMIN, OTHER_ADMIN, PLAIN, GROUPLESS = (ObjectId() for _ in range(5))
LINK = ObjectId()
SENT = {"body": "", "device_id": None, "created_at": datetime.now(timezone.utc)}


def everything(db) -> dict:
    return {name: list(db[name].find().sort("_id", 1)) for name in sorted(db.list_collection_names())}


def start(db, test_settings) -> int:
    """Starts a server of its own on this database and answers its health status."""
    settings = test_settings.model_copy(update={"db_name": db.name})
    with TestClient(create_app(settings, pusher=Pusher())) as c:
        return c.get("/health").status_code


@pytest.fixture
def old_db(raw_db, test_settings):
    """A database of its own in the old shape. Not the shared one: the move renames and drops
    collections, and the server the other tests use is running on that."""
    name = f"{test_settings.db_name}_move"
    raw_db.client.drop_database(name)
    db = raw_db.client[name]
    db.applications.insert_many(
        [
            {"_id": ObjectId(TANK), "name": "Tank Gauge", "slug": "tank-gauge"},
            {"_id": ObjectId(GATE), "name": "ANPR Gate", "slug": "anpr-gate", "groupId": "left-over"},
        ]
    )
    # As the old server made it: these rules and this index stay with the collection if it is renamed.
    db.create_collection("application_users", validator={"$jsonSchema": {"required": ["applicationId", "userId", "operations"]}})
    db.application_users.create_index([("applicationId", ASCENDING), ("userId", ASCENDING)], unique=True)
    link = {"_id": LINK, "applicationId": TANK, "userId": str(OWNER), "operations": ["read"]}
    db.application_users.insert_one(link | {"note": "typed in by hand"})  # a field of its own: it has to come along
    db.groups.insert_many(
        [
            {"_id": ObjectId(YARD), "name": "Yard", "slug": "yard", "applicationIds": [TANK, GATE]},
            {"_id": ObjectId(SHOP), "name": "Shop", "slug": "shop", "applicationIds": []},
            {"_id": ObjectId(OFFICE), "name": "Office", "slug": "office"},  # never had the list
        ]
    )
    db.messages.insert_many(
        [
            SENT | {"title": "camelCase", "applicationId": TANK},
            SENT | {"title": "snake_case", "application_id": None},
            SENT | {"title": "both old names", "applicationId": TANK, "application_id": None},
            SENT | {"title": "neither"},
            SENT | {"title": "moved already", "notification_id": GATE, "application_id": TANK},
        ]
    )
    db.users.insert_many(
        [
            {"_id": OWNER, "username": "owner", "role": "owner", "groupIds": [SHOP, YARD]},
            {"_id": ADMIN, "username": "admin", "role": "admin", "groupIds": ObjectId(YARD)},  # by hand: the one id where the list goes
            # The one group as old records have it, and a roleId typed in empty: still no role record.
            {"_id": OTHER_ADMIN, "username": "admin2", "role": "admin", "groupId": YARD, "roleId": None},
            {"_id": PLAIN, "username": "plain", "groupIds": [YARD]},
            {"_id": GROUPLESS, "username": "groupless", "role": "admin"},
        ]
    )
    yield db
    raw_db.client.drop_database(name)


def test_the_move_takes_an_old_database_to_the_shape_the_server_reads(old_db, test_settings):
    old = everything(old_db)
    with pytest.raises(RuntimeError, match="move_old_data.py"):  # the server won't serve it as it is
        start(old_db, test_settings)
    assert everything(old_db) == old

    move(old_db)
    moved = everything(old_db)
    assert sorted(moved) == ["groups", "messages", "notification_users", "notifications", "roles", "users"]
    assert moved["notifications"] == old["applications"]  # the same records, ids and all, under the new name
    link = {"_id": LINK, "notificationId": TANK, "userId": str(OWNER), "operations": ["read"], "note": "typed in by hand"}
    assert moved["notification_users"] == [link]
    # The new collection has the server's rules: the two ids, as text, once per pair.
    with pytest.raises(WriteError, match="failed validation"):
        old_db.notification_users.insert_one({"notificationId": TANK})
    with pytest.raises(DuplicateKeyError):
        old_db.notification_users.insert_one({"notificationId": TANK, "userId": str(OWNER)})
    assert [(g["name"], g.get("notificationIds"), "applicationIds" in g) for g in moved["groups"]] == [
        ("Yard", [TANK, GATE], False),
        ("Shop", [], False),
        ("Office", None, False),
    ]
    assert [(m["title"], m.get("notification_id", "no field")) for m in moved["messages"]] == [
        ("camelCase", TANK),
        ("snake_case", None),
        ("both old names", TANK),
        ("neither", "no field"),
        ("moved already", GATE),  # the id it had under the new name stays
    ]
    assert not any("applicationId" in m or "application_id" in m for m in moved["messages"])

    # A role text becomes a record of the user's first group, shared by everyone in the group who had that text.
    roles = {str(role["_id"]): (role["slug"], role.get("groupId", "no group")) for role in moved["roles"]}
    assert sorted(roles.values()) == [("admin", YARD), ("admin", "no group"), ("owner", SHOP)]
    users = {user["username"]: user for user in moved["users"]}
    assert roles[users["owner"]["roleId"]] == ("owner", SHOP)
    assert users["admin"]["roleId"] == users["admin2"]["roleId"] and roles[users["admin"]["roleId"]] == ("admin", YARD)
    # In no group, so their role is in none yet: they keep it all the same.
    assert roles[users["groupless"]["roleId"]] == ("admin", "no group")
    assert not any("role" in user for user in users.values())  # every text went into a record
    assert "roleId" not in users["plain"]

    # A second run changes nothing, and the server now starts and reads what was moved.
    move(old_db)
    assert everything(old_db) == moved
    settings = test_settings.model_copy(update={"db_name": old_db.name})
    with TestClient(create_app(settings, pusher=Pusher())) as c:
        listed = {n["name"]: (n["application_id"], n["group_ids"]) for n in c.get("/notifications").json()}
        assert listed == {"Tank Gauge": (None, [YARD]), "ANPR Gate": (None, [YARD])}  # their applications come afterwards
        roles_served = [c.get(f"/users/{user}/detail").json()["role"] for user in (OWNER, ADMIN, OTHER_ADMIN, GROUPLESS, PLAIN)]
        assert roles_served == ["owner", "admin", "admin", "admin", None]
        assert c.get("/notification_users").json() == [
            {"id": str(LINK), "notification_id": TANK, "user_id": str(OWNER), "operations": ["read"]}
        ]
        about = {m["title"]: m["notification_id"] for m in c.get("/messages").json()}
        assert about == {"camelCase": TANK, "snake_case": None, "both old names": TANK, "neither": None, "moved already": GATE}


def test_the_move_stops_when_old_applications_and_notifications_both_hold_records(old_db):
    # The links name records of applications, so those are the old ones: but notifications is taken.
    old_db.notifications.insert_one({"name": "Price Board", "slug": "price-board", "applicationId": "a" * 24})
    before = everything(old_db)
    with pytest.raises(SystemExit, match="Nothing was changed"):
        move(old_db)
    assert everything(old_db) == before


def test_the_move_stops_when_only_a_message_names_the_old_applications_and_notifications_holds_records(old_db):
    # No link and no group names them any more: the messages still do, and going on would leave those
    # pointing at ids that are in the wrong collection.
    old_db.application_users.delete_many({})
    old_db.groups.update_many({}, {"$unset": {"applicationIds": ""}})
    old_db.notifications.insert_one({"name": "Price Board", "slug": "price-board", "applicationId": "a" * 24})
    before = everything(old_db)
    with pytest.raises(SystemExit, match="Nothing was changed"):
        move(old_db)
    assert everything(old_db) == before


def test_a_role_typed_in_as_a_list_is_no_role_text_and_stays_as_it_is(old_db, test_settings):
    listed = {"_id": ObjectId(), "username": "listed", "role": ["admin"]}
    old_db.users.insert_one(dict(listed))
    move(old_db)  # the rules of roles refuse a slug that is a list: taken for a role text, it stopped every run
    assert old_db.users.find_one(listed["_id"]) == listed
    assert start(old_db, test_settings) == 200  # served without a role, as such a record always was


def test_what_is_typed_in_under_an_old_name_after_the_move_is_renamed_and_the_collections_stay(old_db, test_settings):
    move(old_db)
    # In use since: there are applications in the new meaning.
    depot = {"_id": ObjectId(), "name": "Depot", "slug": "depot"}
    old_db.applications.insert_one(depot)
    assert start(old_db, test_settings) == 200
    # Then, out of habit, a group's list, a link and a message are put in by hand under the names they used to have.
    day = old_db.groups.insert_one({"name": "Day", "slug": "day", "applicationIds": [GATE]}).inserted_id
    old_db.application_users.insert_one({"applicationId": GATE, "userId": str(ADMIN), "operations": ["write"]})
    old_db.messages.insert_one(SENT | {"title": "typed in later", "applicationId": GATE})
    with pytest.raises(RuntimeError, match="move_old_data.py") as refused:
        start(old_db, test_settings)
    for named in ("1 record(s) in application_users", "applicationIds on the group(s) Day", "messages that still say"):
        assert named in str(refused.value)

    lines = move(old_db)
    # What the old names point at are notifications, so applications holds the new ones: left alone, and said so.
    assert list(old_db.applications.find()) == [depot]
    assert "applications: left as they are (1 records): no link from before the move names them" in lines
    assert old_db.notifications.count_documents({}) == 2
    assert old_db.groups.find_one(day) == {"_id": day, "name": "Day", "slug": "day", "notificationIds": [GATE]}
    assert old_db.notification_users.find_one({"notificationId": GATE, "userId": str(ADMIN)})["operations"] == ["write"]
    assert "application_users" not in old_db.list_collection_names()
    typed = old_db.messages.find_one({"title": "typed in later"})
    assert (typed["notification_id"], "applicationId" in typed) == (GATE, False)
    assert start(old_db, test_settings) == 200


def test_a_notification_users_renamed_by_hand_is_made_again_with_todays_rules(old_db, test_settings):
    old_db.application_users.insert_one({"applicationId": GATE, "userId": str(OWNER), "operations": []})  # a second one of the owner's
    old_db.application_users.rename("notification_users")  # by hand: the old rules, index and field name come along
    old_db.create_collection("application_users")  # and the old server, started once more, made its own again: empty
    with pytest.raises(RuntimeError, match="2 record\\(s\\) of notification_users that still say applicationId"):
        start(old_db, test_settings)

    move(old_db)
    assert "application_users" not in old_db.list_collection_names()
    links = sorted((link["notificationId"], link["userId"], link["operations"]) for link in old_db.notification_users.find())
    assert links == sorted([(TANK, str(OWNER), ["read"]), (GATE, str(OWNER), [])])
    assert old_db.notification_users.count_documents({"applicationId": {"$exists": True}}) == 0
    unique = [index["key"] for index in old_db.notification_users.index_information().values() if index.get("unique")]
    assert unique == [[("notificationId", 1), ("userId", 1)]]  # the new pair, and no longer the old one
    with pytest.raises(WriteError, match="failed validation"):
        old_db.notification_users.insert_one({"applicationId": TANK, "userId": str(ADMIN), "operations": []})
    assert old_db.notifications.count_documents({}) == 2  # the rest was moved as usual
    assert start(old_db, test_settings) == 200


def test_application_users_and_a_copy_made_by_hand_both_holding_records_stop_the_move(old_db):
    # Copied, not renamed: which of the two to keep is not the script's to say.
    old_db.notification_users.insert_many(list(old_db.application_users.find()))
    before = everything(old_db)
    with pytest.raises(SystemExit, match="Nothing was changed: application_users holds records"):
        move(old_db)
    assert everything(old_db) == before


def test_a_bridge_renamed_by_hand_with_its_records_still_has_the_old_index_and_is_made_again(old_db, test_settings):
    old_db.application_users.rename("notification_users")
    old_db.notification_users.update_many({}, {"$rename": {"applicationId": "notificationId"}}, bypass_document_validation=True)
    # Nothing says applicationId any more, but the old unique index would take a user's second link for a repeat.
    with pytest.raises(RuntimeError, match="the index notification_users had as application_users"):
        start(old_db, test_settings)

    move(old_db)
    link = {"_id": LINK, "notificationId": TANK, "userId": str(OWNER), "operations": ["read"], "note": "typed in by hand"}
    assert list(old_db.notification_users.find()) == [link]
    old_db.notification_users.insert_one({"notificationId": GATE, "userId": str(OWNER)})  # the owner's second link
    assert start(old_db, test_settings) == 200


@pytest.mark.parametrize("left", ["a message naming one", "messages naming none", "role texts"])
def test_an_old_database_with_no_links_left_is_told_by_what_else_is_from_before(old_db, test_settings, left):
    old_db.application_users.delete_many({})
    old_db.groups.update_many({}, {"$unset": {"applicationIds": ""}})
    if left != "role texts":
        old_db.users.update_many({}, {"$unset": {"role": ""}})
    if left == "messages naming none":  # the applications they named were deleted since
        old_db.messages.update_many({"applicationId": {"$exists": True}}, {"$set": {"applicationId": str(ObjectId())}})
        old_db.messages.update_many({"application_id": {"$exists": True}}, {"$set": {"application_id": None}})
    if left == "role texts":
        old_db.messages.update_many({}, {"$unset": {"applicationId": "", "application_id": ""}})
    found = "user\\(s\\) whose role is still text" if left == "role texts" else "messages that still say applicationId or application_id"
    with pytest.raises(RuntimeError, match=found):
        start(old_db, test_settings)
    old = list(old_db.applications.find().sort("_id", 1))
    move(old_db)
    # Records from before, no notifications and no roles collection yet: these are the old applications, today's notifications.
    assert list(old_db.notifications.find().sort("_id", 1)) == old
    assert "applications" not in old_db.list_collection_names()
    assert start(old_db, test_settings) == 200


def test_todays_applications_are_not_taken_for_the_old_ones(old_db, test_settings):
    old_db.client.drop_database(old_db.name)  # a database that never had the old shape
    assert start(old_db, test_settings) == 200  # today's server makes its collections, roles among them
    old_db.applications.insert_many([{"name": "Depot", "slug": "depot"}, {"name": "Forecourt", "slug": "forecourt"}])
    day = old_db.groups.insert_one({"name": "Day", "slug": "day", "applicationIds": []}).inserted_id  # by hand, out of habit
    with pytest.raises(RuntimeError, match="applicationIds on the group\\(s\\) Day"):
        start(old_db, test_settings)

    lines = move(old_db)
    # No notifications yet, but a roles collection: the server of today has run here, so these are its applications.
    assert "applications: left as they are (2 records): no link from before the move names them" in lines
    assert (old_db.applications.count_documents({}), old_db.notifications.count_documents({})) == (2, 0)
    assert old_db.groups.find_one(day)["notificationIds"] == []
    assert start(old_db, test_settings) == 200


def test_a_link_typed_in_with_the_id_under_both_names_keeps_the_new_one(old_db, test_settings):
    move(old_db)
    depot = old_db.applications.insert_one({"name": "Depot", "slug": "depot"}).inserted_id  # an application of today
    typed = {"notificationId": GATE, "userId": str(ADMIN), "applicationId": str(depot), "operations": ["write"]}
    old_db.notification_users.insert_one(typed)
    with pytest.raises(RuntimeError, match="1 record\\(s\\) of notification_users that still say applicationId"):
        start(old_db, test_settings)

    move(old_db)  # no stop: under the old name the link names nothing the move goes by
    links = sorted((l["notificationId"], l["userId"], l["operations"], "applicationId" in l) for l in old_db.notification_users.find())
    assert links == sorted([(TANK, str(OWNER), ["read"], False), (GATE, str(ADMIN), ["write"], False)])
    assert (old_db.applications.count_documents({}), old_db.notifications.count_documents({})) == (1, 2)
    assert start(old_db, test_settings) == 200


@pytest.mark.parametrize("bad_link", [{"userId": str(ADMIN), "operations": "read"}, {"operations": ["read"]}])
def test_a_link_the_new_rules_refuse_stops_the_move_by_its_id_and_the_next_run_finishes(old_db, test_settings, bad_link):
    # operations as text, or no user at all: typed in past the old rules.
    bad = old_db.application_users.insert_one({"applicationId": GATE} | bad_link, bypass_document_validation=True).inserted_id
    with pytest.raises(SystemExit, match=f"Stopped at the application_users record {bad}"):
        move(old_db)
    assert old_db.application_users.count_documents({}) == 2  # nothing is lost: the old collection is still whole

    old_db.application_users.update_one({"_id": bad}, {"$set": {"userId": str(ADMIN), "operations": ["read"]}})  # corrected by hand
    move(old_db)
    assert old_db.notification_users.count_documents({}) == 2 and "application_users" not in old_db.list_collection_names()
    assert start(old_db, test_settings) == 200


def test_the_move_keeps_the_record_a_pair_already_has_under_the_new_name(old_db):
    pair = {"notificationId": TANK, "userId": str(OWNER)}
    old_db.notification_users.insert_one(pair | {"operations": ["write"]})
    lines = move(old_db)
    assert [link["operations"] for link in old_db.notification_users.find(pair)] == [["write"]]
    assert "application_users" not in old_db.list_collection_names()
    # The old record went with its collection, so the line shows it whole.
    [line] = [line for line in lines if line.startswith("application_users")]
    assert "0 records copied" in line and "1 not copied, their pair already had a record" in line and "typed in by hand" in line


def test_a_group_with_the_list_under_both_names_keeps_both_and_the_move_says_so(old_db, test_settings):
    old_db.groups.update_one({"_id": ObjectId(SHOP)}, {"$set": {"applicationIds": [TANK], "notificationIds": [GATE]}})
    lines = move(old_db)
    assert "groups: applicationIds renamed notificationIds on 1; 1 already had notificationIds and keep both lists (the old one is not read)" in lines
    shop = old_db.groups.find_one({"_id": ObjectId(SHOP)})
    assert (shop["applicationIds"], shop["notificationIds"]) == ([TANK], [GATE])
    assert start(old_db, test_settings) == 200  # such a group is not what stops the server
