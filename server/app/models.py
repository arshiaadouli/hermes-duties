from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

DEVICE_ID_PATTERN = r"^[A-Za-z0-9_-]{8,64}$"

DeviceId = Annotated[str, Field(pattern=DEVICE_ID_PATTERN)]


class MessageIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(default="", max_length=4000)
    device_id: DeviceId | None = Field(
        default=None,
        description="Send to one device (the id shown in the app). Leave out to send to every device.",
    )


class Message(BaseModel):
    id: str
    title: str
    body: str
    device_id: str | None
    created_at: datetime

    @classmethod
    def from_doc(cls, doc: dict[str, Any]) -> "Message":
        return cls(
            id=str(doc["_id"]),
            title=doc["title"],
            body=doc["body"],
            device_id=doc.get("device_id"),
            created_at=doc["created_at"],
        )


class SentMessage(Message):
    delivered: int = Field(
        description="How many devices FCM or APNs accepted the push for. "
        "Every device still gets the message from GET /messages when the app opens.",
    )


class DeviceRegistration(BaseModel):
    platform: Literal["android", "ios"]
    push_token: str | None = Field(
        default=None,
        min_length=1,
        max_length=4096,
        description="The phone's FCM (Android) or APNs (iPhone) token. "
        "null: the phone has no token, so clear the stored one. "
        "Left out: keep whatever is stored.",
    )
    apns_environment: Literal["development", "production"] | None = Field(
        default=None,
        description="iPhone only: which APNs server the token belongs to.",
    )


class Device(BaseModel):
    id: str
    platform: str | None
    can_push: bool
    first_seen: datetime
    last_seen: datetime
