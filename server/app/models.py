from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

DEVICE_ID_PATTERN = r"^[A-Za-z0-9_-]{8,64}$"

DeviceId = Annotated[str, Field(pattern=DEVICE_ID_PATTERN)]


class MessageIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(default="", max_length=4000)
    short_body: str | None = Field(
        default=None,
        max_length=1000,
        description="Optional short version of the body, for the banner and the app's list. "
        "If left out, the banner shows the first 1000 bytes of body and the list its first 50 characters.",
    )
    device_id: DeviceId | None = Field(
        default=None,
        description="Send to one device (the id shown in the app). Leave out to send to every device.",
    )
    actionable: bool = Field(
        default=False,
        description="true: the banner has Accept and Decline buttons, with the same title and text. "
        "On Android that banner has no picture.",
    )
    image_path: str | None = Field(
        default=None,
        max_length=1000,
        description="Absolute path of an ANPR event picture (or of the event folder) under the "
        "server's entry folder, e.g. /mnt/anpr/entry/2026-12-08/15-16-47@510/1RS3CO.jpg. "
        "The phones get resized copies by link, never this path.",
    )


class ImageUrls(BaseModel):
    """Signed links to a message's pictures. Each link never changes, so phones can cache it."""

    banner: str = Field(description="Small vehicle picture, the one shown in the notification.")
    detail: str = Field(description="The full frame, resized, for the details screen.")
    plate: str | None = Field(default=None, description="The plate crop. Missing when the plate was not read.")


class Message(BaseModel):
    id: str
    title: str
    body: str
    short_body: str | None
    device_id: str | None
    created_at: datetime
    images: ImageUrls | None = None

    @classmethod
    def from_doc(cls, doc: dict[str, Any], images: dict[str, str] | None = None) -> "Message":
        return cls(
            id=str(doc["_id"]),
            title=doc["title"],
            body=doc["body"],
            short_body=doc.get("short_body"),
            device_id=doc.get("device_id"),
            created_at=doc["created_at"],
            images=ImageUrls(**images) if images else None,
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
