"""Moves a database from before notifications and roles to the shape the server reads now.

    python move_old_data.py

Run it once, with the server stopped, then start the server. It reads DB_URI and DB_NAME
from .env, like the server. Running it again changes nothing.

What it does:
  1. renames the applications collection notifications (the old applications are the notifications)
  2. copies application_users into notification_users, with applicationId as notificationId, and drops it
     (a notification_users that was renamed by hand, and still says applicationId or has its old index, is made again the same way)
  3. renames applicationIds to notificationIds on every group
  4. renames applicationId / application_id to notification_id on every message
  5. turns each user's role text into a record of the roles collection, and points the user at it

A record that someone later types in under an old name (applicationIds on a group, say) makes the
server refuse to start again; this script then renames just that, and leaves the collections alone.

Left for you afterwards: add the applications (POST /applications) and say which one each
notification belongs to (PUT /notifications/{id} with application_id).
"""

from bson import ObjectId
from pymongo import ASCENDING, MongoClient
from pymongo.database import Database
from pymongo.errors import WriteError

from app.config import Settings
from app.devices import group_ids_of
from app.models import NOTIFICATION_USER_RULES, OLD_GROUPS, OLD_LINK_INDEX, OLD_LINKS, OLD_MESSAGES, OLD_USERS, ROLE_RULES


def move(db: Database) -> list[str]:
    """Answers one line per step, saying what it did."""
    done = []
    names = set(db.list_collection_names())

    # Renamed by hand, notification_users still has its old rules and its old index, and applicationId in its
    # records unless those were renamed by hand as well.
    by_hand = "notification_users" in names and (
        db.notification_users.count_documents(OLD_LINKS) or OLD_LINK_INDEX in db.notification_users.index_information()
    )
    if by_hand and "application_users" in names:
        if db.application_users.count_documents({}):
            raise SystemExit(
                "Nothing was changed: application_users holds records, and notification_users still has records or the "
                "index from before the move as well. Keep one of the two collections and drop the other by hand, then run this again."
            )
        db.application_users.drop()  # empty: the old server makes it again at each of its starts
        names.discard("application_users")
    old_links = list(db.notification_users.find() if by_hand else db.application_users.find() if "application_users" in names else [])
    old_groups = list(db.groups.find(OLD_GROUPS))

    # The old links name the old applications, which are today's notifications. Where those records are
    # says whether the applications collection still holds them, or already the new applications.
    # Where a link has the id under both names the new one counts, here and in the copy below.
    named = [link.get("notificationId") or link.get("applicationId") for link in old_links]
    named += [n for group in old_groups if isinstance(group["applicationIds"], list) for n in group["applicationIds"]]
    named += db.messages.distinct("applicationId") + db.messages.distinct("application_id")
    old_ids = [ObjectId(n) for n in named if isinstance(n, (str, ObjectId)) and ObjectId.is_valid(n)]
    still_there = "applications" in names and db.applications.count_documents({"_id": {"$in": old_ids}})
    has_notifications = "notifications" in names and db.notifications.count_documents({})
    if still_there and has_notifications:
        raise SystemExit(
            f"Nothing was changed: {still_there} record(s) of applications are named under a name from before the move "
            "(applicationId on a link or a message, applicationIds on a group: the server's refusal to start says which), "
            "and notifications holds records too. If they are applications of today, the old name is the slip: take that "
            "field off those records, or rename it and give it notification ids. If they are applications from before "
            "the move, put them into notifications by hand (the old applications are the notifications). Then run this again."
        )
    if "applications" in names:
        count = db.applications.count_documents({})
        # Named by nothing, but with records from before, no notifications yet and no roles collection (today's
        # server makes one at its first start, so with one these are today's applications): the plain old database.
        from_before = old_links or old_groups or db.messages.count_documents(OLD_MESSAGES) or db.users.count_documents(OLD_USERS)
        if still_there or (from_before and not has_notifications and "roles" not in names):
            if "notifications" in names:
                db.notifications.drop()  # empty
            db.applications.rename("notifications")
            done.append(f"applications: renamed notifications ({count} records)")
        elif count:
            done.append(f"applications: left as they are ({count} records): no link from before the move names them")

    if by_hand:
        db.notification_users.rename("application_users")  # so the copy below makes it again, with today's rules
        names = names - {"notification_users"} | {"application_users"}
    if "application_users" in names:
        # Copied, not renamed: a renamed collection would keep its old rules and its unique index on applicationId.
        if "notification_users" not in names:
            db.create_collection("notification_users", validator=NOTIFICATION_USER_RULES)
        db.notification_users.create_index([("notificationId", ASCENDING), ("userId", ASCENDING)], unique=True)
        copied, left_out = 0, []
        for doc in old_links:
            # Every other field of the record goes with it: the old collection is dropped below.
            kept = {key: value for key, value in doc.items() if key not in ("applicationId", "notificationId", "userId")}
            try:
                pair = {"notificationId": str(doc.get("notificationId") or doc["applicationId"]), "userId": str(doc["userId"])}
                # By the pair, so a second run, or a pair that already has a record under the new name, adds nothing.
                there = db.notification_users.find_one(pair, {"_id": 1})
                if there is None:
                    db.notification_users.insert_one(kept | pair | {"operations": doc.get("operations") or []})
                    copied += 1
                elif there["_id"] != doc["_id"]:  # not this record from a run that stopped: another one of the same pair
                    left_out.append(doc)
            except (KeyError, WriteError):  # an id is missing, or the new collection's rules refuse the record
                raise SystemExit(
                    f"Stopped at the application_users record {doc['_id']}: it does not fit notification_users, which takes "
                    "the two ids as text ids and operations as a list of the known ones, each once. Correct or delete that "
                    "record by hand, then run this again: what is already moved stays as it is, and nothing is lost."
                ) from None
        db.application_users.drop()
        done.append(
            f"application_users: {copied} records copied into notification_users, then dropped"
            # Shown whole: these went with the old collection, and the pair's other record may say something else.
            + (f"; {len(left_out)} not copied, their pair already had a record: {left_out}" if left_out else "")
        )

    renamed = db.groups.update_many(OLD_GROUPS, {"$rename": {"applicationIds": "notificationIds"}})
    both = db.groups.count_documents({"applicationIds": {"$exists": True}})  # the ones that had notificationIds already
    done.append(
        f"groups: applicationIds renamed notificationIds on {renamed.modified_count}"
        + (f"; {both} already had notificationIds and keep both lists (the old one is not read)" if both else "")
    )

    # One name for the id, whichever old name a row has it under; a notification_id the row already has stays.
    renamed = db.messages.update_many(
        OLD_MESSAGES,
        [
            {"$set": {"notification_id": {"$ifNull": ["$notification_id", {"$ifNull": ["$applicationId", "$application_id"]}]}}},
            {"$unset": ["applicationId", "application_id"]},
        ],
    )
    done.append(f"messages: applicationId / application_id renamed notification_id on {renamed.modified_count}")

    if "roles" not in names:
        db.create_collection("roles", validator=ROLE_RULES)
    given = 0
    for user in db.users.find(OLD_USERS):
        # One role per group and text: everyone in the group with that text shares it. A user in several
        # groups gets the role of the first, and a user in no group a role in none; PUT /roles/{id} moves it.
        group_ids = group_ids_of(user)
        role = {"slug": user["role"], "groupId": group_ids[0] if group_ids else None}
        found = db.roles.find_one(role, {"_id": 1})
        if not found and not group_ids:
            del role["groupId"]  # the collection's rules take a group as text or not at all
        role_id = found["_id"] if found else db.roles.insert_one(role).inserted_id
        db.users.update_one({"_id": user["_id"]}, {"$set": {"roleId": str(role_id)}, "$unset": {"role": ""}})
        given += 1
    done.append(f"users: role text turned into a role record for {given}")
    return done


if __name__ == "__main__":
    settings = Settings()
    client = MongoClient(settings.db_uri)
    try:
        for line in move(client[settings.db_name]):
            print(line)
    finally:
        client.close()
