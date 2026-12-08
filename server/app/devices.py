"""The devices collection: one record per phone, keyed by the app's device id."""

from datetime import datetime, timezone
from typing import Any

from pymongo import ReturnDocument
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


async def register_device(db: AsyncDatabase, device_id: str, reg: DeviceRegistration) -> Device:
    now = utcnow()
    update: dict[str, Any] = {
        "$set": {"platform": reg.platform, "apns_environment": reg.apns_environment, "last_seen": now},
        "$setOnInsert": {"first_seen": now},
    }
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


async def push_targets(db: AsyncDatabase, device_id: str | None) -> list[PushTarget]:
    """Devices with a token: just that one when device_id is given, else every one."""
    query = dict(HAS_TOKEN) if device_id is None else {**HAS_TOKEN, "_id": device_id}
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
