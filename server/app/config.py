from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVER_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = SERVER_DIR / ".env"


class Settings(BaseSettings):
    """Read from server/.env. Real environment variables take precedence."""

    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    db_uri: str
    db_name: str
    # Where `python -m app` listens. 0.0.0.0 means every network the computer is
    # on, so phones on the same Wi-Fi/LAN can reach it. 127.0.0.1 would be this
    # computer only. 8002 because 8000 and 8001 are taken on the dev computer.
    host: str = "0.0.0.0"
    port: int = 8002
    # Optional shared secret. When set, every call needs the header `X-API-Key: <value>` but the ones
    # the phone app makes without a key: login, GET /messages, the pictures, its own registration
    # (PUT /devices/{id}) and reading notifications.
    api_key: str | None = None
    # The app's login (POST /login) hands out Clerk sessions with this: the Secret key
    # from the Clerk dashboard > API keys. Unset: nobody can log in.
    clerk_secret_key: str | None = None
    # Email (app/mail.py): the password of the mailbox the mail is sent from.
    # Unset: no mail can be sent.
    smtp_password: str | None = None

    # Android pushes (FCM): the Firebase service-account JSON. Unset: Android is skipped.
    firebase_credentials: Path | None = None
    # iPhone pushes (APNs): the .p8 key, its key ID, the team ID and the app's
    # bundle ID. Any of them unset: iPhones are skipped.
    apns_key_file: Path | None = None
    apns_key_id: str | None = None
    apns_team_id: str | None = None
    apns_bundle_id: str | None = None

    # Pictures in notifications. The caller of POST /messages gives the absolute path
    # of an event picture under anpr_entry_root; the server copies resized versions
    # into media_dir and serves them to the phones at public_base_url.
    anpr_entry_root: Path = Path("/mnt/anpr/entry")
    media_dir: Path = Path("media")
    # How the PHONE reaches this server, e.g. http://100.108.33.91:8002. The server
    # listens on 0.0.0.0, so it cannot work this out itself. Unset: no pictures.
    public_base_url: str | None = None
    # Signs the picture links. Falls back to api_key. Unset (and no api_key): no pictures.
    media_secret: str | None = None
    # Resized pictures older than this are deleted.
    media_retention_days: int = 30
    # How long a new event's files may take to finish appearing before the
    # notification goes out without a picture.
    anpr_wait_seconds: float = 5.0

    @field_validator(
        "firebase_credentials",
        "apns_key_file",
        "public_base_url",
        "media_secret",
        "clerk_secret_key",
        "smtp_password",
        mode="before",
    )
    @classmethod
    def _empty_means_unset(cls, value):
        """FIREBASE_CREDENTIALS= (empty) means not configured, not the current folder."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("firebase_credentials", "apns_key_file", "media_dir", mode="after")
    @classmethod
    def _relative_to_server_dir(cls, path: Path | None) -> Path | None:
        """secrets/x.json means server/secrets/x.json, wherever the server is started from."""
        if path is None or path.is_absolute():
            return path
        return SERVER_DIR / path

    @property
    def signing_secret(self) -> str | None:
        return self.media_secret or self.api_key

    @property
    def images_enabled(self) -> bool:
        return bool(self.public_base_url and self.signing_secret)
