from datetime import datetime
from typing import Annotated, Any, Literal, get_args

from pydantic import AfterValidator, AliasChoices, BaseModel, ConfigDict, Field

DEVICE_ID_PATTERN = r"^[A-Za-z0-9_-]{8,64}$"

DeviceId = Annotated[str, Field(pattern=DEVICE_ID_PATTERN)]

# The ids MongoDB gives groups and users.
OBJECT_ID_PATTERN = r"^[0-9a-f]{24}$"
ObjectIdText = Annotated[str, Field(pattern=OBJECT_ID_PATTERN)]

# What a user may do in a notification.
Operation = Literal["read", "write"]

# The notification_users collection: which users are in which notifications, one record per pair,
# with what the user may do there. A record, whatever its operations, is what gets a user the notification's
# pushes and messages. MongoDB checks these rules itself, so a record put in by hand follows them too.
NOTIFICATION_USER_RULES = {
    "$jsonSchema": {
        "required": ["notificationId", "userId"],  # operations may be left out: nothing yet
        "properties": {
            # Ids as text only, so the unique index sees a pair once however it was typed in.
            "notificationId": {"bsonType": "string", "pattern": OBJECT_ID_PATTERN},
            "userId": {"bsonType": "string", "pattern": OBJECT_ID_PATTERN},
            "operations": {"bsonType": "array", "uniqueItems": True, "items": {"enum": list(get_args(Operation))}},
        },
    }
}

# The roles collection: a role belongs to one group, and many users can have it. Only the slug
# is compulsory here, so a role put in by hand can get its group afterwards; POST /roles asks for both.
ROLE_RULES = {
    "$jsonSchema": {
        "required": ["slug"],
        "properties": {
            "slug": {"bsonType": "string"},  # may be empty
            # The group's id as text, as devices and users keep it.
            "groupId": {"bsonType": "string"},
        },
    }
}

# A group from before applications were renamed notifications: it still lists them under the old
# name only. The server refuses to start on these and move_old_data.py renames the list, so both ask the same.
OLD_GROUPS = {"applicationIds": {"$exists": True}, "notificationIds": {"$exists": False}}
# The same for a record of notification_users: the collection was renamed by hand, its records were not.
OLD_LINKS = {"applicationId": {"$exists": True}}
# The unique index application_users had: it stays on a collection renamed by hand, and counts a user's second link as a repeat.
OLD_LINK_INDEX = "applicationId_1_userId_1"
# And for a message: the id of what it is about, under either name it had before notification_id.
OLD_MESSAGES = {"$or": [{"applicationId": {"$exists": True}}, {"application_id": {"$exists": True}}]}
# And for a user: the role still as text, and no role record to point at (roleId missing, null or typed in empty).
# $not array: a role typed in as a list was never read as one, and the rules of roles refuse it as a slug.
OLD_USERS = {"role": {"$type": "string", "$ne": "", "$not": {"$type": "array"}}, "roleId": {"$in": [None, ""]}}

GroupName = Annotated[str, Field(min_length=1, max_length=200)]
Slug = Annotated[
    str,
    Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$", description="Letters, digits, - and _ only."),
]
PersonName = Annotated[str, Field(max_length=100)]
GroupId = Annotated[str, Field(min_length=1, max_length=64)]


class LoginIn(BaseModel):
    email: str = Field(min_length=1, max_length=200)
    # username: str = Field(min_length=1, max_length=200)
    # password: str = Field(min_length=1, max_length=200)


class LoginCodeIn(LoginIn):
    code: str = Field(min_length=1, max_length=20)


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
    notification_id: ObjectIdText | None = Field(
        default=None,
        # application_id: what senders called it before applications were renamed notifications. The camelCase
        # spellings too: left out of the list, a name is ignored and the message is stored about no notification.
        validation_alias=AliasChoices("notification_id", "notificationId", "application_id", "applicationId"),
        description="The id of the existing notification the message is about: the push then goes only to "
        "the phones of users with a notification_users record for it. Leave out for a message about none.",
    )
    actionable: bool = Field(
        default=False,
        description="true: the banner has buttons, with the same title and text: the ones the app has for "
        "the type of notification the message is about (the notification's slug), or Accept and Decline "
        "for a message about no notification. On Android that banner has no picture.",
    )
    image_path: str | None = Field(
        default=None,
        max_length=1000,
        description="Absolute path of an ANPR event picture (or of the event folder) under the "
        "server's entry folder, e.g. /mnt/anpr/entry/2026-12-08/15-16-47@510/1RS3CO.jpg. "
        "The phones get resized copies by link, never this path.",
    )


class MessageUpdate(BaseModel):
    """Fields left out (or null) keep their value. Only notification_id is different: null takes the message off its notification."""

    model_config = ConfigDict(extra="forbid")  # so a field that can't be changed (device_id, image_path) is refused, not ignored

    title: str | None = Field(default=None, min_length=1, max_length=200)
    body: str | None = Field(default=None, max_length=4000)
    short_body: str | None = Field(default=None, max_length=1000)
    notification_id: ObjectIdText | None = Field(
        default=None, description="The id of an existing notification. null: the message is about none any more."
    )


class ImageUrls(BaseModel):
    """Signed links to a message's pictures. Each link never changes, so phones can cache it."""

    banner: str = Field(description="Small vehicle picture, the one shown in the notification.")
    detail: str = Field(description="The full frame, resized, for the details screen.")
    plate: str | None = Field(default=None, description="The plate crop. Missing when the plate was not read.")

class Keyword(BaseModel):
    # No NUL character: MongoDB refuses one in a search, which would answer 500.
    value: str = Field(min_length=1, max_length=200, pattern=r"^[^\x00]+$")
    before: ObjectIdText | None = Field(
        default=None,
        description="A message's id: answer only matches older than that message, which is how the app asks for the next page.",
    )
    limit: int = Field(default=50, ge=1, le=200)
    user_id: ObjectIdText | None = Field(
        default=None,
        description="The id of the user who is searching: answer only messages about a notification they "
        "have a notification_users record for, and messages about none. Left out: every message.",
    )
class Message(BaseModel):
    id: str
    title: str
    body: str
    short_body: str | None
    device_id: str | None
    # None: sent without one, as every message from before messages had this field.
    notification_id: str | None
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
            # str(): kept as text, but one put in by hand as an ObjectId reads the same.
            notification_id=str(doc["notification_id"]) if doc.get("notification_id") else None,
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
    user_id: ObjectIdText | None = Field(
        default=None,
        description="The id of the user signed in on the phone: a push about a notification goes to the phones "
        "of the users with a notification_users record for it. null: nobody is signed in. Left out: keep whoever is stored.",
    )


class DeviceIn(DeviceRegistration):
    id: DeviceId
    group_id: str = Field(min_length=1, max_length=64, description="The id of an existing group.")


class Device(BaseModel):
    id: str
    platform: str | None
    can_push: bool
    first_seen: datetime
    last_seen: datetime


class DeviceDetail(Device):
    group: dict[str, Any] | None = Field(
        default=None,
        description="Every field of the group the device's groupId points to, with the group's id as `id`. "
        "null when the device has no group, or its group no longer exists.",
    )


class NamedIn(BaseModel):
    """What a group, an application and a notification all have: a name and a slug."""

    name: GroupName
    slug: Slug


class NamedUpdate(BaseModel):
    """Fields left out (or null) keep their value."""

    name: GroupName | None = None
    slug: Slug | None = None


class GroupIn(NamedIn):
    # The groups collection calls the list notificationIds.
    notification_ids: list[ObjectIdText] | None = Field(
        default=None,
        max_length=500,
        # notificationIds: the name the answer carries, so a group can be sent back as it was read.
        validation_alias=AliasChoices("notification_ids", "notificationIds"),
        serialization_alias="notificationIds",
        description="The ids of existing notifications: every notification the group connects to.",
    )


class GroupUpdate(NamedUpdate):
    """Fields left out (or null) keep their value."""

    notification_ids: list[ObjectIdText] | None = Field(
        default=None,
        max_length=500,
        validation_alias=AliasChoices("notification_ids", "notificationIds"),
        serialization_alias="notificationIds",
        description="The ids of existing notifications: every notification the group connects to. "
        "Replaces the whole list; an empty list connects the group to none.",
    )


class ApplicationIn(NamedIn):
    """An application has what a group has: a name and a slug."""


class ApplicationUpdate(NamedUpdate):
    """Fields left out (or null) keep their value."""


class NotificationIn(NamedIn):
    """A notification has a name and a slug too, and belongs to one application."""

    # The notifications collection calls it applicationId.
    application_id: ObjectIdText = Field(serialization_alias="applicationId", description="The id of an existing application.")


class NotificationUpdate(NamedUpdate):
    """Fields left out (or null) keep their value."""

    application_id: ObjectIdText | None = Field(
        default=None, serialization_alias="applicationId", description="The id of an existing application."
    )


# Each operation once and in one order: the collection refuses a list that repeats one.
Operations = Annotated[list[Operation], AfterValidator(lambda operations: sorted(set(operations)))]


class NotificationUserUpdate(BaseModel):
    operations: Operations = Field(description="Everything the user may do in the notification: replaces the whole list.")


class NotificationUserIn(NotificationUserUpdate):
    # The notification_users collection calls these notificationId and userId.
    notification_id: ObjectIdText = Field(serialization_alias="notificationId", description="The id of an existing notification.")
    user_id: ObjectIdText = Field(serialization_alias="userId", description="The id of an existing user.")
    operations: Operations = Field(default=[], description="What the user may do in the notification. Left out: nothing yet.")


class NotificationUser(BaseModel):
    id: str
    notification_id: str
    user_id: str
    operations: list[str]


# A slug's letters, but a role's may be empty.
RoleSlug = Annotated[
    str, Field(max_length=64, pattern=r"^[A-Za-z0-9_-]*$", description="Letters, digits, - and _ only. May be empty.")
]


class RoleIn(BaseModel):
    slug: RoleSlug
    # The roles collection calls it groupId.
    group_id: GroupId = Field(serialization_alias="groupId", description="The id of the existing group the role belongs to.")


class RoleUpdate(BaseModel):
    """Fields left out (or null) keep their value. An empty slug is a value: it is stored."""

    slug: RoleSlug | None = None
    group_id: GroupId | None = Field(
        default=None, serialization_alias="groupId", description="The id of an existing group: moves the role to it."
    )


class Role(BaseModel):
    id: str
    slug: str
    # None: a role put in by hand that has no group yet.
    group_id: str | None


# No spaces: " sam" and "sam" would look the same and be two users.
Username = Annotated[str, Field(min_length=1, max_length=200, pattern=r"^\S+$")]
# The login code is sent here, so it has to look like an address.
# shortcut: the address is not checked to be the user's, so a typo locks them out until someone with the API key corrects it; email a code to it first once users change it on their own.
Email = Annotated[str, Field(max_length=200, pattern=r"^\S+@\S+$")]


class UserIn(BaseModel):
    username: Username
    # Without one the user can't log in until PUT /users/{user_id} gives them one.
    email: Email | None = None
    # The users collection calls these firstName and lastName.
    first_name: PersonName | None = Field(default=None, serialization_alias="firstName")
    last_name: PersonName | None = Field(default=None, serialization_alias="lastName")
    # The users collection calls the list groupIds.
    group_ids: list[GroupId] | None = Field(
        default=None,
        max_length=100,
        serialization_alias="groupIds",
        description="The ids of existing groups: every group the user is in. An empty list takes them out of all.",
    )
    # The users collection calls it roleId.
    role_id: ObjectIdText | None = Field(
        default=None, serialization_alias="roleId", description="The id of an existing role. A user has one role, or none."
    )


class UserUpdate(BaseModel):
    """Fields left out (or null) keep their value. Only role_id is different: null takes the role away."""

    model_config = ConfigDict(extra="forbid")  # so sending a password is refused, not ignored

    username: Username | None = None
    email: Email | None = None
    # The app decides what to show by the role; the server checks none.
    role_id: ObjectIdText | None = Field(
        default=None,
        serialization_alias="roleId",
        description="The id of an existing role. null: the user has no role any more. Left out: they keep theirs.",
    )
    first_name: PersonName | None = Field(default=None, serialization_alias="firstName")
    last_name: PersonName | None = Field(default=None, serialization_alias="lastName")
    group_ids: list[GroupId] | None = Field(
        default=None,
        max_length=100,
        serialization_alias="groupIds",
        description="The ids of existing groups: every group the user is in. An empty list takes them out of all.",
    )


class User(BaseModel):
    """Never carries the password hash a record from before login by emailed code may still hold."""

    id: str
    username: str
    email: str | None
    first_name: str | None
    last_name: str | None
    # None: no role, or a record from before roles were records (its `role` text is no longer read).
    role_id: str | None
    # Text, as it was before roles were records: the app shows it and compares it with "owner".
    role: str | None = Field(
        description="The slug of the role role_id points to. null when the user has none, or it no longer exists."
    )
    group_ids: list[str]


class UserDetail(User):
    groups: list[dict[str, Any]] = Field(
        description="Every field of each group the user is in, with the group's id as `id` and every "
        "field of each of its notifications under `notifications`, and the users in it (`id`, `username`, "
        "`first_name`, `last_name`) under `users`, by username. A group that no longer exists is left out.",
    )


class LoginResult(BaseModel):
    ticket: str = Field(description="A one-use Clerk sign-in token.")
    user: UserDetail = Field(description="The user who signed in, for the app to keep.")
