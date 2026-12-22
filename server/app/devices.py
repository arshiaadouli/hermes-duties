"""The devices collection: one record per phone, keyed by the app's device id."""

from datetime import datetime, timezone
from typing import Any

from bson import ObjectId
from pymongo import ASCENDING, ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from .models import Device, DeviceRegistration
from .push import PushTarget

HAS_TOKEN = {"push_token": {"$type": "string"}}


def utcnow() -> datetime:
    """Current UTC time, cut to milliseconds (the precision MongoDB stores)."""
    now = datetime.now(timezone.utc)
    return now.replace(microsecond=now.microsecond // 1000 * 1000)


def to_device(doc: dict[str, Any]) -> Device:
    return Device(
        id=doc["_id"],
        platform=doc.get("platform"),
        can_push=isinstance(doc.get("push_token"), str),
        first_seen=doc["first_seen"],
        last_seen=doc["last_seen"],
    )


def _as_text(value: Any) -> Any:
    """An id put in by hand as an ObjectId, alone or anywhere inside a list or a sub-record, as text:
    an answer can't carry an ObjectId."""
    if isinstance(value, list):
        return [_as_text(item) for item in value]
    if isinstance(value, dict):
        return {key: _as_text(item) for key, item in value.items()}
    return str(value) if isinstance(value, ObjectId) else value


def to_group(doc: dict[str, Any]) -> dict[str, Any]:
    """All of a group's fields, with its id as text under `id`. An `id` field of its own is left out:
    `id` is always the record's _id."""
    return {"id": str(doc["_id"]), **{key: _as_text(value) for key, value in doc.items() if key not in ("_id", "id")}}


def group_ids_of(doc: dict[str, Any]) -> list[str]:
    """The ids of the groups a user is in, as text."""
    group_ids = doc.get("groupIds")
    if group_ids is None:  # a record from before a user could be in many groups has one id, in groupId
        group_ids = doc.get("groupId")
    if not isinstance(group_ids, list):  # that one id, or one typed in by hand where the list goes
        group_ids = [group_ids] if group_ids else []
    # str(): an id is kept as text, but one stored as an ObjectId reads the same.
    return [str(group_id) for group_id in group_ids]


def notification_ids_of(group: dict[str, Any]) -> list[str]:
    """The notifications a group connects to, as text ids: one stored as an ObjectId reads the same.
    Anything typed in by hand that is not a list reads as none."""
    ids = group.get("notificationIds")
    return [str(n) for n in ids] if isinstance(ids, list) else []


async def notification_ids_of_user(db: AsyncDatabase, user_id: str) -> list[str]:
    """The notifications a user has a notification_users record for, whatever its operations, as text ids."""
    return [link["notificationId"] async for link in db.notification_users.find({"userId": user_id}, {"notificationId": 1})]


async def notifications_with_groups(
    db: AsyncDatabase, groups: dict[str, dict[str, Any]], only: Any = None
) -> list[dict[str, Any]]:
    """Every notification with all its fields, by name. A group lists the notifications it connects
    to in its notificationIds; each notification gets the ids of those groups under `group_ids`,
    and the id of the application it belongs to under `application_id`.
    groups: what groups_by_id answers. only: the _id of the one notification to answer, or a query
    on _id such as {"$in": [...]}, in place of all."""
    # shortcut: reads the whole notifications collection, fine for dozens of notifications; query only the listed ids once there are thousands.
    which = {} if only is None else {"_id": only}
    notifications = [to_group(doc) async for doc in db.notifications.find(which).sort("name", ASCENDING).limit(500)]
    listed = {group_id: set(notification_ids_of(group)) for group_id, group in groups.items()}
    return [
        {
            # A groupId left on a record from before groups kept the list is not read, so not shown.
            **{key: value for key, value in n.items() if key not in ("groupId", "groupIds", "applicationId")},
            # None: a record from before notifications belonged to an application.
            "application_id": n.get("applicationId"),
            "group_ids": [group_id for group_id, ids in listed.items() if n["id"] in ids],
        }
        for n in notifications
    ]


async def groups_by_id(db: AsyncDatabase) -> dict[str, dict[str, Any]]:
    """Every group with all its fields, keyed by its id as text: the form a device keeps in groupId."""
    # shortcut: reads the whole groups collection, fine for dozens of groups; query only the listed ids once there are thousands.
    return {group["id"]: group for group in [to_group(doc) async for doc in db.groups.find()]}


async def register_device(
    db: AsyncDatabase, device_id: str, reg: DeviceRegistration, group_id: str | None = None
) -> Device:
    """group_id: put the device in this group. Left out: its group stays as it is."""
    now = utcnow()
    update: dict[str, Any] = {
        "$set": {"platform": reg.platform, "apns_environment": reg.apns_environment, "last_seen": now},
        "$setOnInsert": {"first_seen": now},
    }
    if group_id is not None:
        update["$set"]["groupId"] = group_id
    if "user_id" in reg.model_fields_set:  # left out: whoever is signed in stays
        update["$set"]["userId"] = reg.user_id
    if "push_token" in reg.model_fields_set:
        if reg.push_token is None:
            update["$unset"] = {"push_token": ""}
        else:
            # One token, one device: a phone that got a new device id (app data
            # cleared) must not receive every broadcast twice.
            await db.devices.update_many(
                {"push_token": reg.push_token, "_id": {"$ne": device_id}},
                {"$unset": {"push_token": ""}},
            )
            update["$set"]["push_token"] = reg.push_token

    doc = await db.devices.find_one_and_update(
        {"_id": device_id}, update, upsert=True, return_document=ReturnDocument.AFTER
    )
    return to_device(doc)


async def push_targets(db: AsyncDatabase, device_id: str | None, notification_id: str | None) -> list[PushTarget]:
    """Devices with a token: just that one when device_id is given, else every one.
    With notification_id, only the devices of users with a notification_users record for it, whatever
    its operations: a device nobody is signed in on gets nothing."""
    query = dict(HAS_TOKEN) if device_id is None else {**HAS_TOKEN, "_id": device_id}
    if notification_id is not None:
        links = db.notification_users.find({"notificationId": notification_id}, {"userId": 1})
        query["userId"] = {"$in": [link["userId"] async for link in links]}
    return [
        PushTarget(
            device_id=doc["_id"],
            platform=doc["platform"],
            token=doc["push_token"],
            apns_environment=doc.get("apns_environment"),
        )
        async for doc in db.devices.find(query)
        if doc.get("platform") in ("android", "ios")
    ]


async def forget_token(db: AsyncDatabase, device_id: str, token: str) -> None:
    """Drop a dead token, unless the phone has registered a different one since."""
    await db.devices.update_one({"_id": device_id, "push_token": token}, {"$unset": {"push_token": ""}})
