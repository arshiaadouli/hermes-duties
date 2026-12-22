import asyncio
import contextlib
import logging
import re
import secrets
import shutil
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Annotated
from .mail import get_random_code, mail_send
import httpx2
from bson import ObjectId
from fastapi.middleware.cors import CORSMiddleware
from fastapi import APIRouter, Body, Depends, FastAPI, Header, HTTPException, Path, Query, Request, status
from fastapi.responses import FileResponse
from pydantic import BaseModel
from pymongo import ASCENDING, DESCENDING, AsyncMongoClient, ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from . import auth, images
from .config import Settings
from .devices import (
    HAS_TOKEN,
    forget_token,
    group_ids_of,
    groups_by_id,
    notification_ids_of,
    notification_ids_of_user,
    notifications_with_groups,
    push_targets,
    register_device,
    to_device,
    to_group,
    utcnow,
)
from .models import (
    ApplicationIn,
    ApplicationUpdate,
    DEVICE_ID_PATTERN,
    Device,
    DeviceDetail,
    DeviceIn,
    DeviceRegistration,
    GroupId,
    GroupIn,
    GroupUpdate,
    LoginCodeIn,
    LoginIn,
    LoginResult,
    Message,
    MessageIn,
    MessageUpdate,
    NOTIFICATION_USER_RULES,
    NotificationIn,
    NotificationUpdate,
    NotificationUser,
    NotificationUserIn,
    NotificationUserUpdate,
    OBJECT_ID_PATTERN,
    OLD_GROUPS,
    OLD_LINK_INDEX,
    OLD_LINKS,
    OLD_MESSAGES,
    OLD_USERS,
    ROLE_RULES,
    Role,
    RoleIn,
    RoleUpdate,
    SentMessage,
    User,
    UserDetail,
    UserIn,
    UserUpdate,
)
from .push import PushNotice, PushResult, Pusher, action_category, shorten_for_banner

logger = logging.getLogger(__name__)


def get_db(request: Request) -> AsyncDatabase:
    return request.app.state.db


def get_pusher(request: Request) -> Pusher:
    return request.app.state.pusher


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


async def require_api_key(
    request: Request,
    x_api_key: Annotated[str | None, Header()] = None,
) -> None:
    expected = request.app.state.settings.api_key
    if expected and not secrets.compare_digest((x_api_key or "").encode(), expected.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing or wrong X-API-Key header")


Db = Annotated[AsyncDatabase, Depends(get_db)]
PusherDep = Annotated[Pusher, Depends(get_pusher)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
ObjectIdPath = Annotated[str, Path(pattern=OBJECT_ID_PATTERN)]

# A picture never changes once written, so phones and browsers may keep it for good.
MEDIA_CACHE_CONTROL = "public, max-age=31536000, immutable"
SWEEP_EVERY_SECONDS = 24 * 60 * 60
# How long an emailed login code works, and how many guesses at it are allowed.
CODE_MINUTES = 10
CODE_TRIES = 5
# What a user is told about the others in their groups: enough to list them, not their email, role or other groups.
MEMBER_FIELDS = {"id", "username", "first_name", "last_name"}

router = APIRouter()


@router.get("/health")
async def health(db: Db, pusher: PusherDep) -> dict[str, str | bool]:
    """Checks the database, and says which push services are set up."""
    await db.command("ping")
    return {"status": "ok", "fcm": pusher.fcm_enabled, "apns": pusher.apns_enabled}

@router.post("/email_send", status_code=status.HTTP_200_OK, dependencies=[Depends(require_api_key)])
async def email_send(receiver: Annotated[str, Body(embed=True)], subject: Annotated[str, Body(embed=True)]) -> dict:
    """Send an email with a verification code to the specified receiver."""
    try:
        await asyncio.to_thread(mail_send, receiver, subject, get_random_code())
        return {"status": "success", "message": f"Email sent to {receiver}."}
    except Exception as e:
        logger.error("Failed to send email to %s: %s", receiver, e)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"Failed to send email: {str(e)}")
    
    
@router.post("/login")
async def login(creds: LoginIn, db: Db, settings: SettingsDep) -> dict[str, str]:
    """Step one of the app's login: emails a code to an address the users collection has.
    /login/verify then trades the code for the session. No API key: the app has none."""
    # shortcut: asking for a new code gives fresh tries, so only the mail server's speed slows code guessing; fine on a private network, add a per-email limit before this faces the internet.
    if not settings.clerk_secret_key:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Login is not set up on this server: set CLERK_SECRET_KEY"
        )
    if not await db.users.find_one({"email": creds.email}, {"_id": 1}):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "No account for that email")
    code = get_random_code()
    # One code per address: a new one replaces the last.
    await db.login_codes.replace_one(
        {"_id": creds.email},
        {"code": code, "expires_at": utcnow() + timedelta(minutes=CODE_MINUTES), "tries_left": CODE_TRIES},
        upsert=True,
    )
    try:
        await asyncio.to_thread(mail_send, creds.email, "Your verification code", code)
    except Exception as e:
        # The reason stays in the log: this route answers anyone.
        logger.error("Failed to send the login code to %s: %s", creds.email, e)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Couldn't send the email, try again") from e
    return {"status": "sent"}


@router.post("/login/verify")
async def login_verify(creds: LoginCodeIn, db: Db, settings: SettingsDep) -> LoginResult:
    """Step two of the app's login: trades the emailed code for a one-use Clerk sign-in
    token ("ticket") that the app turns into its session. With it comes the user's own
    record, their role and every group they are in, each with its notifications and its users,
    which the app keeps for its Settings screen."""
    # Takes a try and reads the code in one step, so guesses sent at the same moment can't share a try.
    sent = await db.login_codes.find_one_and_update(
        {"_id": creds.email, "expires_at": {"$gt": utcnow()}, "tries_left": {"$gt": 0}},
        {"$inc": {"tries_left": -1}},
    )
    if not sent or not secrets.compare_digest(sent["code"].encode(), creds.code.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong or expired code")
    user = await db.users.find_one({"email": creds.email})
    if not user:  # deleted since the code was sent
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong or expired code")
    try:
        async with httpx2.AsyncClient(timeout=10) as http:
            ticket = await auth.clerk_ticket(http, settings.clerk_secret_key, user)
    except httpx2.HTTPError as e:
        # Clerk's answer says what is wrong (bad key, usernames turned off, ...).
        reason = e.response.text if isinstance(e, httpx2.HTTPStatusError) else repr(e)
        logger.warning("Clerk gave no session for %s: %s", creds.email, reason)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Couldn't start a session, try again") from e
    detail = await _user_detail(db, _to_user(user, await _role_slugs(db)))
    # Only now, so trouble at Clerk doesn't cost the user their code. A code works once.
    await db.login_codes.delete_one({"_id": creds.email})
    return LoginResult(ticket=ticket, user=detail)


async def _existing_notification(db: AsyncDatabase, notification_id: str) -> dict:
    notification = await db.notifications.find_one({"_id": ObjectId(notification_id)}, {"slug": 1})
    if notification is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"No notification with id {notification_id}")
    return notification


@router.post("/messages", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_api_key)])
async def send_message(msg: MessageIn, db: Db, pusher: PusherDep, settings: SettingsDep) -> SentMessage:
    """Store a message, then push it to the devices it is meant for.
    The message is saved first, so a push that fails costs only the banner.
    With image_path, resized copies of the event's pictures are made first; if that
    fails the message still goes out, without them."""
    notification = await _existing_notification(db, msg.notification_id) if msg.notification_id else None
    event = None
    if msg.image_path:
        if not settings.images_enabled:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Pictures are not set up on this server: set PUBLIC_BASE_URL and MEDIA_SECRET (or API_KEY)",
            )
        try:
            event = await asyncio.to_thread(images.locate, msg.image_path, settings.anpr_entry_root)
        except images.ImageError as e:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from e

    doc = {
        "title": msg.title,
        "body": msg.body,
        # The app's list shows this as the preview; 50 characters of body when the caller gave none.
        "short_body": msg.short_body or msg.body[:50],
        "device_id": msg.device_id,
        "notification_id": msg.notification_id,
        "created_at": utcnow(),
    }
    await db.messages.insert_one(doc)  # adds doc["_id"]
    kinds = await _ingest_images(db, settings, doc["_id"], event) if event else None
    picture_urls = images.urls_for(settings, str(doc["_id"]), kinds)
    message = Message.from_doc(doc, picture_urls)

    targets = await push_targets(db, msg.device_id, msg.notification_id)
    notice = PushNotice(
        message.id,
        message.title,
        shorten_for_banner(msg.short_body or msg.body),
        images=picture_urls or {},
        # The buttons go by the type of notification the message is about.
        category=action_category((notification or {}).get("slug")) if msg.actionable else None,
    )
    results = await pusher.send(notice, targets)
    for target, result in zip(targets, results):
        if result == PushResult.TOKEN_DEAD:
            await forget_token(db, target.device_id, target.token)
    delivered = sum(result == PushResult.ACCEPTED for result in results)
    return SentMessage(**message.model_dump(), delivered=delivered)



async def _ingest_images(db: AsyncDatabase, settings: Settings, message_id, event: images.Event) -> list[str] | None:
    """Make the resized copies and note them on the message. None if that failed."""
    try:
        kinds = await asyncio.to_thread(images.ingest, str(message_id), event, settings)
    except Exception as e:
        # A missing file is expected now and then; anything else deserves the traceback.
        logger.warning("Message %s goes out without pictures: %s", message_id, e, exc_info=not isinstance(e, images.ImageError))
        return None
    await db.messages.update_one({"_id": message_id}, {"$set": {"images": kinds}})
    return kinds


@router.get("/media/{message_id}/{filename}")
async def get_media(
    message_id: Annotated[str, Path(pattern=images.MESSAGE_ID_PATTERN)],
    filename: Annotated[str, Path(pattern=images.FILENAME_PATTERN)],
    settings: SettingsDep,
    sig: Annotated[str, Query(max_length=64)] = "",
) -> FileResponse:
    """One resized picture. The link carries a signature, because the phone's
    notification system fetches banner pictures without any headers."""
    if not settings.images_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such picture")
    kind = filename.removesuffix(".jpg")
    if not images.verify(settings.signing_secret, message_id, kind, sig):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Bad or missing signature")
    file = settings.media_dir / message_id / filename
    if not file.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such picture")
    return FileResponse(file, media_type="image/jpeg", headers={"Cache-Control": MEDIA_CACHE_CONTROL})


async def _message_page(db: AsyncDatabase, settings: Settings, query: dict, before: str | None, limit: int) -> list[Message]:
    """One page of the messages that match `query`, newest first: the ones older than the
    message with id `before`, or the newest when there is none. Asking by message, not by
    position, keeps the pages in step when new messages arrive between two of them."""
    if before:
        last = await db.messages.find_one({"_id": ObjectId(before)}, {"created_at": 1})
        if last is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such message")
        # The id settles the order of two messages saved in the same millisecond.
        older = [{"created_at": {"$lt": last["created_at"]}}, {"created_at": last["created_at"], "_id": {"$lt": last["_id"]}}]
        query = {"$and": [query, {"$or": older}]}
    cursor = db.messages.find(query).sort([("created_at", DESCENDING), ("_id", DESCENDING)]).limit(limit)
    return [Message.from_doc(doc, images.urls_for(settings, str(doc["_id"]), doc.get("images"))) async for doc in cursor]


async def _for_user(db: AsyncDatabase, user_id: str | None) -> dict:
    """The part of a query on messages that keeps a user to their own: the messages about a
    notification they have a notification_users record for, and the ones about none. No user: every message."""
    if user_id is None:
        return {}
    ids = await notification_ids_of_user(db, user_id)
    # None: also a message saved before messages had a notification_id. An id is kept as text,
    # but one stored as an ObjectId matches too.
    return {"notification_id": {"$in": [None, *ids, *(ObjectId(n) for n in ids if ObjectId.is_valid(n))]}}


@router.get("/messages")
async def list_messages(
    db: Db,
    settings: SettingsDep,
    device_id: Annotated[str | None, Query(pattern=DEVICE_ID_PATTERN)] = None,
    user_id: Annotated[str | None, Query(pattern=OBJECT_ID_PATTERN)] = None,
    before: Annotated[str | None, Query(pattern=OBJECT_ID_PATTERN)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[Message]:
    """Newest first. With device_id: messages to everyone plus messages to that device.
    Without it: only messages to everyone. With user_id (who is signed in): of those, only the
    messages about a notification the user has a notification_users record for, and the ones about none.
    With before (a message's id): only messages older than that one, which is how the app asks
    for the next page."""
    query = {"device_id": None} if device_id is None else {"device_id": {"$in": [None, device_id]}}
    return await _message_page(db, settings, query | await _for_user(db, user_id), before, limit)

from .models import Keyword
@router.post("/messages/keyword", dependencies=[Depends(require_api_key)])
async def get_messages_by_keyword(db: Db, settings: SettingsDep, keyword: Keyword) -> list[Message]:
    """Messages whose title or body has the keyword, newest first, a page at a time as GET /messages.
    With user_id, only among the messages GET /messages lists for that user."""
    value = re.escape(keyword.value)  # the keyword is text to find, not a pattern: "(" alone is no pattern at all
    query = {
        "$or": [
            { "title": { "$regex": value, "$options": "i" } },
            { "body":  { "$regex": value, "$options": "i" } }
        ]
    } | await _for_user(db, keyword.user_id)
    return await _message_page(db, settings, query, keyword.before, keyword.limit)


# The API key, unlike GET /messages: this answers a message sent to one device without asking for that device's id.
@router.get("/messages/{message_id}", dependencies=[Depends(require_api_key)])
async def get_message(message_id: ObjectIdPath, db: Db, settings: SettingsDep) -> Message:
    """One message, whoever it was sent to, in the form GET /messages lists them."""
    doc = await db.messages.find_one({"_id": ObjectId(message_id)})
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No message with id {message_id}")
    return Message.from_doc(doc, images.urls_for(settings, message_id, doc.get("images")))


@router.put("/messages/{message_id}", dependencies=[Depends(require_api_key)])
async def update_message(message_id: ObjectIdPath, changes: MessageUpdate, db: Db, settings: SettingsDep) -> Message:
    """Change a stored message's title, body, short_body or the notification it is about
    (notification_id null: about none). A field left out keeps its value; a preview (short_body)
    the sender wrote stays when only the body changes. Nothing is pushed again: a phone shows the
    change when it next reads its messages."""
    fields = _sent_fields(changes)
    if fields.get("notification_id"):
        await _existing_notification(db, fields["notification_id"])
    by_id = {"_id": ObjectId(message_id)}
    if "body" in fields and "short_body" not in fields:
        # The app's list shows the preview: one that was cut from the old body is cut from the new one.
        old = await db.messages.find_one(by_id, {"body": 1, "short_body": 1})
        if old and old.get("short_body") == (old.get("body") or "")[:50]:
            fields["short_body"] = fields["body"][:50]
    doc = await db.messages.find_one_and_update(by_id, {"$set": fields}, return_document=ReturnDocument.AFTER)
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No message with id {message_id}")
    return Message.from_doc(doc, images.urls_for(settings, message_id, doc.get("images")))


@router.delete("/messages/{message_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_api_key)])
async def delete_message(message_id: ObjectIdPath, db: Db, settings: SettingsDep) -> None:
    """Remove a stored message and its resized pictures. A banner a phone already shows stays there."""
    # shortcut: a phone whose list ends at this message gets 404 for its next page until it reloads the list; page by the id's own time once messages are deleted often.
    if not (await db.messages.delete_one({"_id": ObjectId(message_id)})).deleted_count:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No message with id {message_id}")
    await asyncio.to_thread(shutil.rmtree, settings.media_dir / message_id, ignore_errors=True)

@router.put("/devices/{device_id}")
async def put_device(
    device_id: Annotated[str, Path(pattern=DEVICE_ID_PATTERN)],
    registration: DeviceRegistration,
    db: Db,
) -> Device:
    """The app calls this on every start and whenever its push token changes.
    No API key: the app has none, like GET /messages."""
    return await register_device(db, device_id, registration)


async def _existing_group(db: AsyncDatabase, group_id: str) -> dict:
    group = (await groups_by_id(db)).get(group_id)
    if group is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"No group with id {group_id}")
    return group


@router.post("/devices", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_api_key)])
async def create_device(new: DeviceIn, db: Db) -> DeviceDetail:
    """Add a new device, in a group. A device that is already registered is left alone (409)."""
    group = await _existing_group(db, new.group_id)
    if await db.devices.find_one({"_id": new.id}, {"_id": 1}):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Device {new.id} is already registered")
    device = await register_device(db, new.id, new, group_id=new.group_id)
    return DeviceDetail(**device.model_dump(), group=group)


@router.put("/devices/{device_id}/group", dependencies=[Depends(require_api_key)])
async def set_device_group(
    device_id: Annotated[str, Path(pattern=DEVICE_ID_PATTERN)],
    group_id: Annotated[str, Body(embed=True, min_length=1, max_length=64)],
    db: Db,
) -> DeviceDetail:
    """Move an existing device to another group. Nothing else about the device changes."""
    group = await _existing_group(db, group_id)
    doc = await db.devices.find_one_and_update(
        {"_id": device_id}, {"$set": {"groupId": group_id}}, return_document=ReturnDocument.AFTER
    )
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No device with id {device_id}")
    return DeviceDetail(**to_device(doc).model_dump(), group=group)


@router.get("/devices", dependencies=[Depends(require_api_key)])
async def list_devices(db: Db) -> list[DeviceDetail]:
    """Each device with the whole record of its group, found by the device's groupId."""
    groups = await groups_by_id(db)
    cursor = db.devices.find().sort("last_seen", DESCENDING).limit(500)
    return [
        # str(): groupId is kept as text, but one stored as an ObjectId matches too.
        DeviceDetail(**to_device(doc).model_dump(), group=groups.get(str(doc.get("groupId"))))
        async for doc in cursor
    ]


# ?group_ids=a&group_ids=b: at least one is required.
GroupIdsQuery = Annotated[list[GroupId], Query()]


# The two nulls that are a value: sent as null, a user's role_id takes their role away and a
# message's notification_id takes it off its notification. Each with the name its collection uses.
TAKEN_AWAY_BY_NULL = {"role_id": "roleId", "notification_id": "notification_id"}


def _sent_fields(body: BaseModel) -> dict:
    """The fields the caller sent, under the names the collection uses."""
    fields = body.model_dump(by_alias=True, exclude_none=True)
    for name, stored in TAKEN_AWAY_BY_NULL.items():
        if name in body.model_fields_set and stored not in fields:
            fields[stored] = None
    if not fields:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Nothing to change: send at least one field")
    return fields


async def _group_fields(db: AsyncDatabase, body: GroupIn | GroupUpdate) -> dict:
    """What to store for the fields the caller sent."""
    fields = _sent_fields(body)
    if "notificationIds" in fields:
        fields["notificationIds"] = list(dict.fromkeys(fields["notificationIds"]))  # each notification once
        wanted = {"_id": {"$in": [ObjectId(n) for n in fields["notificationIds"]]}}
        found = {str(doc["_id"]) async for doc in db.notifications.find(wanted, {"_id": 1})}
        missing = [n for n in fields["notificationIds"] if n not in found]
        if missing:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"No notification with id {', '.join(missing)}")
    return fields


@router.post("/groups", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_api_key)])
async def create_group(new: GroupIn, db: Db) -> dict:
    """Add a group, connected to the notifications in notification_ids if sent. Devices are put in
    it with POST /devices or PUT /devices/{id}/group, and roles with POST /roles."""
    doc = await _group_fields(db, new)
    await db.groups.insert_one(doc)  # adds doc["_id"]
    return to_group(doc)


@router.put("/groups/{group_id}", dependencies=[Depends(require_api_key)])
async def update_group(group_id: ObjectIdPath, changes: GroupUpdate, db: Db) -> dict:
    """Change a group's name or slug, or the notifications it connects to: notification_ids
    replaces the whole list. A field left out keeps its value."""
    doc = await db.groups.find_one_and_update(
        {"_id": ObjectId(group_id)}, {"$set": await _group_fields(db, changes)}, return_document=ReturnDocument.AFTER
    )
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No group with id {group_id}")
    return to_group(doc)


@router.get("/groups", dependencies=[Depends(require_api_key)])
async def list_groups(db: Db) -> list[dict]:
    """Every group with all its fields, by name."""
    return [to_group(doc) async for doc in db.groups.find().sort("name", ASCENDING).limit(500)]


@router.delete("/groups/{group_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_api_key)])
async def delete_group(group_id: ObjectIdPath, db: Db) -> None:
    """Remove a group that no device, user or role is in. First move its devices with
    PUT /devices/{id}/group, take its users out with PUT /users/{id}, and delete its roles
    or move them with PUT /roles/{id}."""
    if not await db.groups.find_one({"_id": ObjectId(group_id)}, {"_id": 1}):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No group with id {group_id}")
    # A device, user or role keeps a group's id as text; one stored as an ObjectId counts too.
    ids = {"$in": [group_id, ObjectId(group_id)]}
    devices = await db.devices.count_documents({"groupId": ids})
    # A user's groups are in groupIds; a record from before that has the one groupId.
    users = await db.users.count_documents({"$or": [{"groupIds": ids}, {"groupIds": None, "groupId": ids}]})
    roles = await db.roles.count_documents({"groupId": ids})
    if devices or users or roles:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{devices} device(s), {users} user(s) and {roles} role(s) are still in this group: move the "
            "devices to another group, take the users out of it, and delete its roles or move them first",
        )
    await db.groups.delete_one({"_id": ObjectId(group_id)})


@router.get("/notifications")
async def list_notifications(db: Db) -> list[dict]:
    """Every notification with all its fields, by name. No API key: the app's Settings screen reads it, and the app has none."""
    return await notifications_with_groups(db, await groups_by_id(db))


@router.get("/notifications/{notification_id}")
async def get_notification(notification_id: ObjectIdPath, db: Db) -> dict:
    """One notification, in the form GET /notifications lists them. No API key, like that list."""
    found = await notifications_with_groups(db, await groups_by_id(db), ObjectId(notification_id))
    if not found:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No notification with id {notification_id}")
    return found[0]


@router.get("/groups/{group_id}/notifications")
async def list_notifications_by_group(group_id: str, db: Db) -> list[dict]:
    """The notifications this group connects to (its notificationIds), with all their fields, by
    name. A notification can be in many groups. No API key, like GET /notifications."""
    return [n for n in await notifications_with_groups(db, await groups_by_id(db)) if group_id in n["group_ids"]]


@router.get("/groups/notifications")
async def search_notifications_by_groups(group_ids: GroupIdsQuery, db: Db) -> list[dict]:
    """The notifications any of these groups connects to, each once, in the form GET /notifications
    lists them, by name. A group that doesn't exist adds none. No API key, like GET /notifications."""
    groups = await groups_by_id(db)
    listed = {n for group_id in group_ids if group_id in groups for n in notification_ids_of(groups[group_id])}
    # A group keeps a notification's id as text; the notification's own _id is an ObjectId.
    # The pattern, not ObjectId.is_valid: an id typed in capitals is no notification's anywhere else either.
    wanted = [ObjectId(n) for n in listed if re.fullmatch(OBJECT_ID_PATTERN, n)]
    return await notifications_with_groups(db, groups, {"$in": wanted})


async def _notification_fields(db: AsyncDatabase, body: NotificationIn | NotificationUpdate) -> dict:
    """What to store for the fields the caller sent."""
    fields = _sent_fields(body)
    if "applicationId" in fields and not await db.applications.find_one(
        {"_id": ObjectId(fields["applicationId"])}, {"_id": 1}
    ):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"No application with id {fields['applicationId']}")
    return fields


@router.post("/notifications", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_api_key)])
async def create_notification(new: NotificationIn, db: Db) -> dict:
    """Add a notification to an application. It is in no group until one lists it: PUT /groups/{id} with notification_ids."""
    doc = await _notification_fields(db, new)
    await db.notifications.insert_one(doc)  # adds doc["_id"]
    return (await notifications_with_groups(db, {}, doc["_id"]))[0]  # {}: no group lists it yet


@router.put("/notifications/{notification_id}", dependencies=[Depends(require_api_key)])
async def update_notification(notification_id: ObjectIdPath, changes: NotificationUpdate, db: Db) -> dict:
    """Change a notification's name or slug, or move it to another application. A field left out
    keeps its value. Answers it in the form GET /notifications lists it, with the groups it is in."""
    by_id = {"_id": ObjectId(notification_id)}
    if not (await db.notifications.update_one(by_id, {"$set": await _notification_fields(db, changes)})).matched_count:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No notification with id {notification_id}")
    return (await notifications_with_groups(db, await groups_by_id(db), by_id["_id"]))[0]


@router.delete(
    "/notifications/{notification_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_api_key)]
)
async def delete_notification(notification_id: ObjectIdPath, db: Db) -> None:
    """Remove a notification, take it out of every group's notificationIds, and drop what users may
    do in it. Messages already sent about it keep its id: they are the record of what was sent."""
    if not (await db.notifications.delete_one({"_id": ObjectId(notification_id)})).deleted_count:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No notification with id {notification_id}")
    await db.notification_users.delete_many({"notificationId": notification_id})
    # A group keeps a notification's id as text; one stored as an ObjectId counts too.
    ids = {"$in": [notification_id, ObjectId(notification_id)]}
    # $elemMatch: only lists. $pull fails on a notificationIds typed in by hand as one id, after the notification is gone.
    await db.groups.update_many({"notificationIds": {"$elemMatch": ids}}, {"$pull": {"notificationIds": ids}})


@router.get("/applications", dependencies=[Depends(require_api_key)])
async def list_applications(db: Db) -> list[dict]:
    """Every application with all its fields, by name. Its notifications name it in their application_id."""
    return [to_group(doc) async for doc in db.applications.find().sort("name", ASCENDING).limit(500)]


@router.get("/applications/{application_id}", dependencies=[Depends(require_api_key)])
async def get_application(application_id: ObjectIdPath, db: Db) -> dict:
    """One application, in the form GET /applications lists them."""
    doc = await db.applications.find_one({"_id": ObjectId(application_id)})
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No application with id {application_id}")
    return to_group(doc)


@router.post("/applications", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_api_key)])
async def create_application(new: ApplicationIn, db: Db) -> dict:
    """Add an application. Notifications are put in it with POST /notifications."""
    doc = new.model_dump()
    await db.applications.insert_one(doc)  # adds doc["_id"]
    return to_group(doc)


@router.put("/applications/{application_id}", dependencies=[Depends(require_api_key)])
async def update_application(application_id: ObjectIdPath, changes: ApplicationUpdate, db: Db) -> dict:
    """Change an application's name or slug. A field left out keeps its value."""
    doc = await db.applications.find_one_and_update(
        {"_id": ObjectId(application_id)}, {"$set": _sent_fields(changes)}, return_document=ReturnDocument.AFTER
    )
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No application with id {application_id}")
    return to_group(doc)


@router.delete(
    "/applications/{application_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_api_key)]
)
async def delete_application(application_id: ObjectIdPath, db: Db) -> None:
    """Remove an application that no notification belongs to. First delete its notifications
    or move them with PUT /notifications/{id}."""
    if not await db.applications.find_one({"_id": ObjectId(application_id)}, {"_id": 1}):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No application with id {application_id}")
    # shortcut: a notification added in the same instant as this check keeps the id of an application that is gone, until PUT /notifications/{id} gives it another; check again after the delete once several people administer at once.
    # A notification keeps its application's id as text; one stored as an ObjectId counts too.
    notifications = await db.notifications.count_documents(
        {"applicationId": {"$in": [application_id, ObjectId(application_id)]}}
    )
    if notifications:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{notifications} notification(s) still belong to this application: "
            "delete them or move them to another application first",
        )
    await db.applications.delete_one({"_id": ObjectId(application_id)})


def _to_role(doc: dict) -> Role:
    # Made by this server a role has both fields as text; one put in by hand may not.
    return Role(id=str(doc["_id"]), slug=str(doc.get("slug") or ""), group_id=str(doc["groupId"]) if doc.get("groupId") else None)


@router.get("/roles", dependencies=[Depends(require_api_key)])
async def list_roles(db: Db) -> list[Role]:
    """Every role, by group then slug. A group can have many roles; a role is in one group."""
    cursor = db.roles.find().sort([("groupId", ASCENDING), ("slug", ASCENDING)]).limit(500)
    return [_to_role(doc) async for doc in cursor]


@router.get("/roles/{role_id}", dependencies=[Depends(require_api_key)])
async def get_role(role_id: ObjectIdPath, db: Db) -> Role:
    """One role, in the form GET /roles lists them."""
    doc = await db.roles.find_one({"_id": ObjectId(role_id)})
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No role with id {role_id}")
    return _to_role(doc)


@router.post("/roles", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_api_key)])
async def create_role(new: RoleIn, db: Db) -> Role:
    """Add a role to a group. A user is given it with POST /users or PUT /users/{user_id}."""
    await _existing_group(db, new.group_id)
    doc = new.model_dump(by_alias=True)
    await db.roles.insert_one(doc)  # adds doc["_id"]
    return _to_role(doc)


@router.put("/roles/{role_id}", dependencies=[Depends(require_api_key)])
async def update_role(role_id: ObjectIdPath, changes: RoleUpdate, db: Db) -> Role:
    """Change a role's slug, or move it to another group. A field left out keeps its value.
    The users who have a moved role keep it, whether or not they are in its new group."""
    fields = _sent_fields(changes)
    if "groupId" in fields:
        await _existing_group(db, fields["groupId"])
    doc = await db.roles.find_one_and_update(
        {"_id": ObjectId(role_id)}, {"$set": fields}, return_document=ReturnDocument.AFTER
    )
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No role with id {role_id}")
    return _to_role(doc)


@router.delete("/roles/{role_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_api_key)])
async def delete_role(role_id: ObjectIdPath, db: Db) -> None:
    """Remove a role that no user has. First give its users another role, or none (role_id null),
    with PUT /users/{user_id}."""
    if not await db.roles.find_one({"_id": ObjectId(role_id)}, {"_id": 1}):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No role with id {role_id}")
    # shortcut: a user given this role in the same instant as this check keeps the id of a role that is gone (they then read as having none); check again after the delete once several people administer at once.
    # A user keeps their role's id as text; one stored as an ObjectId counts too.
    users = await db.users.count_documents({"roleId": {"$in": [role_id, ObjectId(role_id)]}})
    if users:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"{users} user(s) still have this role: give them another role, or none, first"
        )
    await db.roles.delete_one({"_id": ObjectId(role_id)})


async def _role_slugs(db: AsyncDatabase) -> dict[str, str]:
    """Each role's slug by the role's id: a user is answered with their role's slug, as `role`."""
    # shortcut: reads every role (the first 500), fine for dozens; look up only the roles of the users answered once there are thousands.
    return {str(doc["_id"]): _to_role(doc).slug async for doc in db.roles.find().limit(500)}


def _to_user(doc: dict, role_slugs: dict[str, str]) -> User:
    """role_slugs: what _role_slugs answers."""
    # str(): an id is kept as text, but one stored as an ObjectId reads the same.
    role_id = str(doc["roleId"]) if doc.get("roleId") else None
    return User(
        id=str(doc["_id"]),
        username=doc["username"],
        email=doc.get("email"),
        first_name=doc.get("firstName"),
        last_name=doc.get("lastName"),
        role_id=role_id,
        role=role_slugs.get(role_id),  # none, or an id that is no role's: no role
        group_ids=group_ids_of(doc),
    )


async def _user_detail(db: AsyncDatabase, details: User) -> UserDetail:
    """A user with every group they are in, each with its notifications and its users: what the
    app keeps for its Settings screen."""
    all_groups = await groups_by_id(db)
    notifications = await notifications_with_groups(db, all_groups)
    # shortcut: reads every user (list_users stops at 500), fine for dozens; query only these groups' users once there are thousands.
    everyone = await list_users(db)
    groups = [
        {
            **all_groups[group_id],
            "notifications": [n for n in notifications if group_id in n["group_ids"]],
            "users": [u.model_dump(include=MEMBER_FIELDS) for u in everyone if group_id in u.group_ids],
        }
        for group_id in details.group_ids
        if group_id in all_groups
    ]
    return UserDetail(**details.model_dump(), groups=groups)


async def _user_fields(db: AsyncDatabase, body: UserIn | UserUpdate, own_id: ObjectId | None = None) -> dict:
    """What to store for the fields the caller sent. own_id: the user being changed; none for a new one."""
    fields = _sent_fields(body)
    if "groupIds" in fields:
        fields["groupIds"] = list(dict.fromkeys(fields["groupIds"]))  # each group once
        missing = set(fields["groupIds"]) - (await groups_by_id(db)).keys()
        if missing:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"No group with id {', '.join(sorted(missing))}")
    if fields.get("roleId") and not await db.roles.find_one({"_id": ObjectId(fields["roleId"])}, {"_id": 1}):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"No role with id {fields['roleId']}")
    # Login finds the user by email, so two users must never share one.
    # shortcut: two requests at the same moment could both pass this check, as only usernames have a unique index; add one on email once every stored email is known to be unique.
    if "email" in fields and await db.users.find_one({"email": fields["email"], "_id": {"$ne": own_id}}, {"_id": 1}):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Email {fields['email']} is taken")
    return fields


@router.post("/users", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_api_key)])
async def create_user(new: UserIn, db: Db) -> User:
    """Add someone who can log in, with their groups and role if sent. Their Clerk account is made at their first login."""
    doc = await _user_fields(db, new)
    try:
        await db.users.insert_one(doc)  # adds doc["_id"]
    except DuplicateKeyError:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Username {new.username} is taken") from None
    return _to_user(doc, await _role_slugs(db))


@router.put("/users/{user_id}", dependencies=[Depends(require_api_key)])
async def update_user(user_id: ObjectIdPath, changes: UserUpdate, db: Db, settings: SettingsDep) -> User:
    """Change a user's username, email, name, role (role_id) or groups. A field left out keeps its
    value; group_ids replaces the whole list, and role_id sent as null takes the role away. A new
    username is given to their Clerk account too; if that fails, the username stays as it was."""
    by_id = {"_id": ObjectId(user_id)}
    fields = await _user_fields(db, changes, by_id["_id"])
    # A role text left from before roles goes with any change of role: beside a role taken away it would read
    # as a record nobody moved, the next start would be refused, and move_old_data.py would give that role back.
    update = {"$set": fields} | ({"$unset": {"role": ""}} if "roleId" in fields else {})
    try:
        old = await db.users.find_one_and_update(by_id, update)  # answers the record as it was
    except DuplicateKeyError:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Username {changes.username} is taken") from None
    if old is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No user with id {user_id}")
    # Without a Clerk key nobody can have logged in, so there is no Clerk account.
    if fields.get("username", old["username"]) != old["username"] and settings.clerk_secret_key:
        try:
            async with httpx2.AsyncClient(timeout=10) as http:
                await auth.rename_clerk_user(http, settings.clerk_secret_key, user_id, fields["username"])
        except httpx2.HTTPError as e:
            reason = e.response.text if isinstance(e, httpx2.HTTPStatusError) else repr(e)
            logger.warning("Clerk account of %s was not renamed: %s", old["username"], reason)
            await db.users.update_one(by_id, {"$set": {"username": old["username"]}})
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY,
                "Couldn't rename the user's Clerk account, so the username was not changed; try again",
            ) from e
    return _to_user(old | fields, await _role_slugs(db))


@router.get("/users", dependencies=[Depends(require_api_key)])
async def list_users(db: Db) -> list[User]:
    """Everyone who can log in, by username. Never their passwords."""
    cursor = db.users.find({}, {"password": 0}).sort("username", ASCENDING).limit(500)
    role_slugs = await _role_slugs(db)
    return [_to_user(doc, role_slugs) async for doc in cursor]





@router.get("/users/{user_id}", dependencies=[Depends(require_api_key)])
async def get_user(user_id: ObjectIdPath, db: Db) -> User:
    """One user, in the form GET /users lists them. Never their password."""
    doc = await db.users.find_one({"_id": ObjectId(user_id)}, {"password": 0})
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No user with id {user_id}")
    return _to_user(doc, await _role_slugs(db))


@router.get("/users/{user_id}/detail", dependencies=[Depends(require_api_key)])
async def get_user_detail(user_id: ObjectIdPath, db: Db) -> UserDetail:
    """One user as POST /login/verify answers them: with their role and their groups, and each
    group's notifications and users. The app asks after a save in Settings, to show what the server has now."""
    return await _user_detail(db, await get_user(user_id, db))


@router.get("/groups/{group_id}/users", dependencies=[Depends(require_api_key)])
async def list_group_users(group_id: str, db: Db) -> list[User]:
    """The users in this group, in the form GET /users lists them, by username. None when there is no such group."""
    # shortcut: reads every user (list_users stops at 500), fine for dozens; query only this group's users once there are thousands.
    return [user for user in await list_users(db) if group_id in user.group_ids]


@router.get("/groups/users", dependencies=[Depends(require_api_key)])
async def search_users_by_groups(group_ids: GroupIdsQuery, db: Db) -> list[User]:
    """The users in any of these groups, each once, in the form GET /users lists them, by
    username. A group that doesn't exist adds none."""
    # A user keeps a group's id as text; one stored as an ObjectId counts too.
    ids = {"$in": group_ids + [ObjectId(g) for g in group_ids if ObjectId.is_valid(g)]}
    # A user's groups are in groupIds; a record from before that has the one groupId.
    which = {"$or": [{"groupIds": ids}, {"groupIds": None, "groupId": ids}]}
    cursor = db.users.find(which, {"password": 0}).sort("username", ASCENDING).limit(500)
    role_slugs = await _role_slugs(db)
    return [_to_user(doc, role_slugs) async for doc in cursor]


# Down here, after /groups/notifications and /groups/users: declared before them it would take those words for an id.
@router.get("/groups/{group_id}", dependencies=[Depends(require_api_key)])
async def get_group(group_id: ObjectIdPath, db: Db) -> dict:
    """One group, in the form GET /groups lists them."""
    doc = await db.groups.find_one({"_id": ObjectId(group_id)})
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No group with id {group_id}")
    return to_group(doc)


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_api_key)])
async def delete_user(user_id: ObjectIdPath, db: Db, settings: SettingsDep) -> None:
    """Remove a user, so they can no longer log in, and their notification_users records with
    them. Their Clerk account is removed first; if that fails, nothing is deleted."""
    user = await db.users.find_one({"_id": ObjectId(user_id)}, {"username": 1})
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No user with id {user_id}")
    if settings.clerk_secret_key:  # without it nobody can have logged in, so there is no Clerk account
        try:
            async with httpx2.AsyncClient(timeout=10) as http:
                await auth.delete_clerk_user(http, settings.clerk_secret_key, user)
        except httpx2.HTTPError as e:
            reason = e.response.text if isinstance(e, httpx2.HTTPStatusError) else repr(e)
            logger.warning("Clerk account of %s was not removed: %s", user.get("username"), reason)
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY, "Couldn't remove the user's Clerk account, so nothing was deleted; try again"
            ) from e
    await db.users.delete_one({"_id": user["_id"]})
    await db.notification_users.delete_many({"userId": user_id})


def _to_notification_user(doc: dict) -> NotificationUser:
    return NotificationUser(
        id=str(doc["_id"]), notification_id=doc["notificationId"], user_id=doc["userId"], operations=doc.get("operations") or []
    )


@router.post("/notification_users", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_api_key)])
async def create_notification_user(new: NotificationUserIn, db: Db) -> NotificationUser:
    """Put a user in a notification, with what they may do there (operations; nothing when left
    out). Whatever the operations, their phones get its pushes and their list its messages.
    A pair has one record: a second is refused (409)."""
    await _existing_notification(db, new.notification_id)
    if not await db.users.find_one({"_id": ObjectId(new.user_id)}, {"_id": 1}):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"No user with id {new.user_id}")
    doc = new.model_dump(by_alias=True)
    try:
        await db.notification_users.insert_one(doc)  # adds doc["_id"]
    except DuplicateKeyError:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This user already has a record for this notification: change that one"
        ) from None
    return _to_notification_user(doc)


@router.get("/notification_users", dependencies=[Depends(require_api_key)])
async def list_notification_users(db: Db) -> list[NotificationUser]:
    """What every user may do in every notification, by notification then user."""
    # shortcut: answers the first 500 records, fine for dozens of users; filter by notification_id or user_id once there are more.
    cursor = db.notification_users.find().sort([("notificationId", ASCENDING), ("userId", ASCENDING)]).limit(500)
    return [_to_notification_user(doc) async for doc in cursor]


@router.get("/notification_users/{notification_user_id}", dependencies=[Depends(require_api_key)])
async def get_notification_user(notification_user_id: ObjectIdPath, db: Db) -> NotificationUser:
    """One record, in the form GET /notification_users lists them."""
    doc = await db.notification_users.find_one({"_id": ObjectId(notification_user_id)})
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No notification_users record with id {notification_user_id}")
    return _to_notification_user(doc)


@router.put("/notification_users/{notification_user_id}", dependencies=[Depends(require_api_key)])
async def update_notification_user(
    notification_user_id: ObjectIdPath, changes: NotificationUserUpdate, db: Db
) -> NotificationUser:
    """Replace what the user may do in the notification. The pair itself can't be changed:
    delete the record and add another."""
    doc = await db.notification_users.find_one_and_update(
        {"_id": ObjectId(notification_user_id)}, {"$set": changes.model_dump()}, return_document=ReturnDocument.AFTER
    )
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No notification_users record with id {notification_user_id}")
    return _to_notification_user(doc)


@router.delete(
    "/notification_users/{notification_user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_api_key)],
)
async def delete_notification_user(notification_user_id: ObjectIdPath, db: Db) -> None:
    """The user may no longer do anything in the notification, and gets no more of its messages."""
    if not (await db.notification_users.delete_one({"_id": ObjectId(notification_user_id)})).deleted_count:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No notification_users record with id {notification_user_id}")


async def _sweep_media(settings: Settings) -> None:
    """Delete old resized pictures at startup and then once a day."""
    while True:
        try:
            removed = await asyncio.to_thread(images.sweep, settings.media_dir, settings.media_retention_days)
            if removed:
                logger.info("Removed %d old picture folder(s) from %s", removed, settings.media_dir)
        except Exception:
            logger.warning("Sweeping old pictures failed", exc_info=True)
        await asyncio.sleep(SWEEP_EVERY_SECONDS)


def create_app(settings: Settings | None = None, pusher: Pusher | None = None) -> FastAPI:
    """pusher: the push senders to use; built from settings at startup when left out."""
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        client = AsyncMongoClient(settings.db_uri, tz_aware=True)
        try:
            db = client[settings.db_name]
            await db.command("ping")  # fail at startup if the database is unreachable
            existing = await db.list_collection_names()
            # Records from before notifications and roles would be read as nothing, or as something else,
            # and a delete would leave half of them behind: better not to serve them at all.
            old = []
            if "application_users" in existing and (count := await db.application_users.count_documents({})):
                old.append(f"{count} record(s) in application_users")
            if count := await db.notification_users.count_documents(OLD_LINKS):
                old.append(f"{count} record(s) of notification_users that still say applicationId")
            elif "notification_users" in existing and OLD_LINK_INDEX in await db.notification_users.index_information():
                old.append("the index notification_users had as application_users")
            if groups := [str(group.get("name")) async for group in db.groups.find(OLD_GROUPS, {"name": 1})]:
                old.append(f"applicationIds on the group(s) {', '.join(groups)}")
            # shortcut: reads through every message at each start, fine for thousands; drop this check once no old server or sender writes here any more.
            if await db.messages.find_one(OLD_MESSAGES, {"_id": 1}):
                old.append("messages that still say applicationId or application_id")
            # Served as they are, these users would have no role: the server never writes the text itself.
            if count := await db.users.count_documents(OLD_USERS):
                old.append(f"{count} user(s) whose role is still text")
            if old:
                raise RuntimeError(
                    f"This database still has records in the shape from before notifications and roles: {'; '.join(old)}. "
                    "Move them first: run `python move_old_data.py` in the server folder, then start the server again."
                )
            await db.messages.create_index([("device_id", ASCENDING), ("created_at", DESCENDING)])
            await db.messages.create_index([("created_at", DESCENDING)])
            # Only devices with a token are indexed: many may have none.
            await db.devices.create_index("push_token", partialFilterExpression=HAS_TOKEN)
            # Login finds a user by username, so two users must never share one.
            await db.users.create_index("username", unique=True)
            # Made here with their rules: the index below alone would make notification_users without them.
            # shortcut: a collection that already exists keeps the rules it was made with; apply changed rules with collMod (needs the dbAdmin role) when they change.
            for name, rules in (("notification_users", NOTIFICATION_USER_RULES), ("roles", ROLE_RULES)):
                if name not in existing:
                    await db.create_collection(name, validator=rules)
            # One record per notification and user.
            await db.notification_users.create_index([("notificationId", ASCENDING), ("userId", ASCENDING)], unique=True)
            app.state.db = db
            app.state.pusher = pusher or Pusher.from_settings(settings)
            sweeper = None
            if settings.images_enabled:
                settings.media_dir.mkdir(parents=True, exist_ok=True)
                sweeper = asyncio.create_task(_sweep_media(settings))
            else:
                logger.warning("Pictures not configured (PUBLIC_BASE_URL / MEDIA_SECRET unset): image_path is refused")
            try:
                yield
            finally:
                if sweeper:
                    sweeper.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await sweeper
                await app.state.pusher.aclose()
        finally:
            await client.close()

    app = FastAPI(title="MessageListener", lifespan=lifespan)
    app.state.settings = settings
    # The web build of the app runs in a browser, which needs CORS to call this server.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(router)
    return app


app = create_app()
