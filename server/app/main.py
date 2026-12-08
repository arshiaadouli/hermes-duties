import logging
import secrets
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi.middleware.cors import CORSMiddleware
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Path, Query, Request, status
from pymongo import ASCENDING, DESCENDING, AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase

from .config import Settings
from .devices import HAS_TOKEN, forget_token, push_targets, register_device, to_device, utcnow
from .models import DEVICE_ID_PATTERN, Device, DeviceRegistration, Message, MessageIn, SentMessage
from .push import PushNotice, PushResult, Pusher, shorten_for_banner

logger = logging.getLogger(__name__)


def get_db(request: Request) -> AsyncDatabase:
    return request.app.state.db


def get_pusher(request: Request) -> Pusher:
    return request.app.state.pusher


async def require_api_key(
    request: Request,
    x_api_key: Annotated[str | None, Header()] = None,
) -> None:
    expected = request.app.state.settings.api_key
    if expected and not secrets.compare_digest((x_api_key or "").encode(), expected.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing or wrong X-API-Key header")


Db = Annotated[AsyncDatabase, Depends(get_db)]
PusherDep = Annotated[Pusher, Depends(get_pusher)]

router = APIRouter()


@router.get("/health")
async def health(db: Db, pusher: PusherDep) -> dict[str, str | bool]:
    """Checks the database, and says which push services are set up."""
    await db.command("ping")
    return {"status": "ok", "fcm": pusher.fcm_enabled, "apns": pusher.apns_enabled}


@router.post("/messages", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_api_key)])
async def send_message(msg: MessageIn, db: Db, pusher: PusherDep) -> SentMessage:
    """Store a message, then push it to the devices it is meant for.
    The message is saved first, so a push that fails costs only the banner."""
    doc = {"title": msg.title, "body": msg.body, "device_id": msg.device_id, "created_at": utcnow()}
    await db.messages.insert_one(doc)  # adds doc["_id"]
    message = Message.from_doc(doc)

    targets = await push_targets(db, msg.device_id)
    notice = PushNotice(message.id, message.title, shorten_for_banner(message.body))
    results = await pusher.send(notice, targets)
    for target, result in zip(targets, results):
        if result == PushResult.TOKEN_DEAD:
            await forget_token(db, target.device_id, target.token)
    delivered = sum(result == PushResult.ACCEPTED for result in results)
    return SentMessage(**message.model_dump(), delivered=delivered)


@router.get("/messages")
async def list_messages(
    db: Db,
    device_id: Annotated[str | None, Query(pattern=DEVICE_ID_PATTERN)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[Message]:
    """Newest first. With device_id: messages to everyone plus messages to that device.
    Without it: only messages to everyone."""
    query = {"device_id": None} if device_id is None else {"device_id": {"$in": [None, device_id]}}
    cursor = db.messages.find(query).sort([("created_at", DESCENDING), ("_id", DESCENDING)]).limit(limit)
    return [Message.from_doc(doc) async for doc in cursor]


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
            try:
                yield
            finally:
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
