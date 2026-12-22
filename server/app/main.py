import asyncio
import contextlib
import logging
import secrets
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi.middleware.cors import CORSMiddleware
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Path, Query, Request, status
from fastapi.responses import FileResponse
from pymongo import ASCENDING, DESCENDING, AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase

from . import images
from .config import Settings
from .devices import HAS_TOKEN, forget_token, push_targets, register_device, to_device, utcnow
from .models import DEVICE_ID_PATTERN, Device, DeviceRegistration, Message, MessageIn, SentMessage
from .push import PushNotice, PushResult, Pusher, shorten_for_banner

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

# A picture never changes once written, so phones and browsers may keep it for good.
MEDIA_CACHE_CONTROL = "public, max-age=31536000, immutable"
SWEEP_EVERY_SECONDS = 24 * 60 * 60

router = APIRouter()


@router.get("/health")
async def health(db: Db, pusher: PusherDep) -> dict[str, str | bool]:
    """Checks the database, and says which push services are set up."""
    await db.command("ping")
    return {"status": "ok", "fcm": pusher.fcm_enabled, "apns": pusher.apns_enabled}


@router.post("/messages", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_api_key)])
async def send_message(msg: MessageIn, db: Db, pusher: PusherDep, settings: SettingsDep) -> SentMessage:
    """Store a message, then push it to the devices it is meant for.
    The message is saved first, so a push that fails costs only the banner.
    With image_path, resized copies of the event's pictures are made first; if that
    fails the message still goes out, without them."""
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
        "created_at": utcnow(),
    }
    await db.messages.insert_one(doc)  # adds doc["_id"]
    kinds = await _ingest_images(db, settings, doc["_id"], event) if event else None
    picture_urls = images.urls_for(settings, str(doc["_id"]), kinds)
    message = Message.from_doc(doc, picture_urls)

    targets = await push_targets(db, msg.device_id)
    notice = PushNotice(
        message.id,
        message.title,
        shorten_for_banner(msg.short_body or msg.body),
        images=picture_urls or {},
        actionable=msg.actionable,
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


@router.get("/messages")
async def list_messages(
    db: Db,
    settings: SettingsDep,
    device_id: Annotated[str | None, Query(pattern=DEVICE_ID_PATTERN)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[Message]:
    """Newest first. With device_id: messages to everyone plus messages to that device.
    Without it: only messages to everyone."""
    query = {"device_id": None} if device_id is None else {"device_id": {"$in": [None, device_id]}}
    cursor = db.messages.find(query).sort([("created_at", DESCENDING), ("_id", DESCENDING)]).limit(limit)
    return [Message.from_doc(doc, images.urls_for(settings, str(doc["_id"]), doc.get("images"))) async for doc in cursor]


@router.put("/devices/{device_id}")
async def put_device(
    device_id: Annotated[str, Path(pattern=DEVICE_ID_PATTERN)],
    registration: DeviceRegistration,
    db: Db,
) -> Device:
    """The app calls this on every start and whenever its push token changes.
    No API key: the app has none, like GET /messages."""
    return await register_device(db, device_id, registration)


@router.get("/devices", dependencies=[Depends(require_api_key)])
async def list_devices(db: Db) -> list[Device]:
    cursor = db.devices.find().sort("last_seen", DESCENDING).limit(500)
    return [to_device(doc) async for doc in cursor]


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
            await db.messages.create_index([("device_id", ASCENDING), ("created_at", DESCENDING)])
            await db.messages.create_index([("created_at", DESCENDING)])
            # Only devices with a token are indexed: many may have none.
            await db.devices.create_index("push_token", partialFilterExpression=HAS_TOKEN)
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
