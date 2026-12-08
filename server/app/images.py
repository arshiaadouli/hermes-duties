"""Pictures for notifications.

An ANPR event is a folder under the entry root holding up to three JPEGs:
    <plate>.jpg               the full frame (~1 MB)
    <plate>.vehicleBody.jpg   the vehicle crop
    <plate>.plate.jpg         the plate crop (missing when the plate was not read)

The caller of POST /messages names one of them (or the folder). `ingest` writes
small copies into the media folder, and the phones fetch those copies by signed
links. A phone never learns a path on this machine, and FCM's 1 MB limit for
notification pictures is respected because the banner copy is resized.
"""

import hashlib
import hmac
import logging
import os
import secrets
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps

from .config import Settings

logger = logging.getLogger(__name__)

KINDS = ("banner", "detail", "plate")
FILENAME_PATTERN = r"^(banner|detail|plate)\.jpg$"
MESSAGE_ID_PATTERN = r"^[0-9a-f]{24}$"

BANNER_MAX_PX = 800
BANNER_QUALITY = 70
DETAIL_MAX_PX = 1600
DETAIL_QUALITY = 80
POLL_SECONDS = 0.25

VEHICLE_SUFFIX = ".vehiclebody.jpg"
PLATE_SUFFIX = ".plate.jpg"


class ImageError(ValueError):
    """The path the caller gave cannot be used. The text is safe to show them."""


@dataclass(frozen=True)
class Event:
    """Where an event's pictures are. stem is None when the caller named the folder."""

    directory: Path
    stem: str | None


def locate(path: str, root: Path) -> Event:
    """Check that path is an existing JPEG, or folder, inside root, and say where the event is.
    Resolves symlinks first, so neither `..` nor a link can step outside root."""
    given = Path(path)
    if not given.is_absolute():
        raise ImageError("image_path must be an absolute path")
    real = Path(os.path.realpath(given))
    if not _inside(real, root):
        raise ImageError("image_path must be inside the ANPR entry folder")
    if real.is_dir():
        return Event(real, None)
    if real.is_file() and real.name.lower().endswith(".jpg"):
        return Event(real.parent, _stem(real.name))
    raise ImageError("image_path is not a .jpg file or folder that exists")


def _inside(path: Path, root: Path) -> bool:
    root_real = Path(os.path.realpath(root))
    return path != root_real and path.is_relative_to(root_real)


def _stem(filename: str) -> str:
    lower = filename.lower()
    for suffix in (VEHICLE_SUFFIX, PLATE_SUFFIX, ".jpg"):
        if lower.endswith(suffix):
            return filename[: len(filename) - len(suffix)]
    return filename


def _find_stem(directory: Path) -> str | None:
    """The plate name of the full-frame picture in an event folder."""
    for entry in sorted(directory.iterdir()):
        name = entry.name.lower()
        if name.endswith(".jpg") and not name.endswith((VEHICLE_SUFFIX, PLATE_SUFFIX)):
            return _stem(entry.name)
    return None


def ingest(message_id: str, event: Event, settings: Settings) -> list[str]:
    """Write the resized copies for a message; return the kinds written ("banner",
    "detail" and, when the plate was read, "plate"). Blocking: run it in a thread.
    The event's files may still be arriving, so wait up to anpr_wait_seconds for them.
    Raises ImageError when none of the pictures turned up."""
    root = settings.anpr_entry_root
    deadline = time.monotonic() + settings.anpr_wait_seconds
    while True:
        full, vehicle, plate = _probe_event(event, root)
        # Wait for both main pictures, unless waiting cannot help (no permission to read
        # one) or the deadline has passed.
        if all(p.path or p.hopeless for p in (full, vehicle)) or time.monotonic() >= deadline:
            break
        time.sleep(POLL_SECONDS)
    for probe in (full, vehicle, plate):
        if probe.hopeless:
            logger.warning("Not allowed to read %s: the picture is skipped", probe.source)
    main = full.path or vehicle.path
    if main is None:
        raise ImageError("no pictures found for the event")

    final = settings.media_dir / message_id
    temp = settings.media_dir / f".{message_id}.tmp"
    shutil.rmtree(temp, ignore_errors=True)
    temp.mkdir(parents=True)
    try:
        # Show the vehicle in the banner; the full frame is the fallback and the detail picture.
        _resize(vehicle.path or main, temp / "banner.jpg", BANNER_MAX_PX, BANNER_QUALITY)
        _resize(main, temp / "detail.jpg", DETAIL_MAX_PX, DETAIL_QUALITY)
        kinds = ["banner", "detail"]
        # The plate crop is tiny and may land after the others; look again now.
        plate_file = plate.path or _probe_event(event, root)[2].path
        if plate_file is not None:
            shutil.copyfile(plate_file, temp / "plate.jpg")
            kinds.append("plate")
        shutil.rmtree(final, ignore_errors=True)
        temp.rename(final)
    except BaseException:
        shutil.rmtree(temp, ignore_errors=True)
        raise
    return kinds


@dataclass(frozen=True)
class _Probe:
    source: Path | None
    path: Path | None = None  # set when the file is there, inside the root, and a complete JPEG
    hopeless: bool = False  # waiting will not help: not allowed to read it, or it leaves the root


def _probe_event(event: Event, root: Path) -> tuple[_Probe, _Probe, _Probe]:
    """Probe the full frame, vehicle crop and plate crop."""
    try:
        stem = event.stem if event.stem is not None else _find_stem(event.directory)
    except OSError:
        stem = None
    if stem is None:
        return _Probe(None), _Probe(None), _Probe(None)
    names = (f"{stem}.jpg", f"{stem}.vehicleBody.jpg", f"{stem}.plate.jpg")
    full, vehicle, plate = (_probe(event.directory / name, root) for name in names)
    return full, vehicle, plate


def _probe(source: Path, root: Path) -> _Probe:
    try:
        real = Path(os.path.realpath(source))
        if not _inside(real, root):
            return _Probe(source, hopeless=True)
        with Image.open(real) as img:
            img.load()  # a file still being written fails here
        return _Probe(source, real)
    except PermissionError:
        return _Probe(source, hopeless=True)
    except (OSError, SyntaxError, ValueError):
        return _Probe(source)


def _resize(source: Path, destination: Path, max_px: int, quality: int) -> None:
    with Image.open(source) as img:
        img.draft("RGB", (max_px, max_px))  # lets the JPEG decoder skip detail we would drop
        img = ImageOps.exif_transpose(img).convert("RGB")
        img.thumbnail((max_px, max_px))
        img.save(destination, "JPEG", quality=quality, optimize=True)


def sweep(media_dir: Path, retention_days: int) -> int:
    """Delete picture folders older than the retention. Returns how many went."""
    if not media_dir.is_dir():
        return 0
    cutoff = time.time() - retention_days * 86400
    removed = 0
    for entry in media_dir.iterdir():
        try:
            if entry.is_dir() and entry.stat().st_mtime < cutoff:
                shutil.rmtree(entry)
                removed += 1
        except OSError:
            logger.warning("Could not remove old pictures %s", entry, exc_info=True)
    return removed


def sign(secret: str, message_id: str, kind: str) -> str:
    digest = hmac.new(secret.encode(), f"{message_id}/{kind}".encode(), hashlib.sha256)
    return digest.hexdigest()[:32]


def verify(secret: str, message_id: str, kind: str, signature: str) -> bool:
    return secrets.compare_digest(signature.encode(), sign(secret, message_id, kind).encode())


def urls_for(settings: Settings, message_id: str, kinds: list[str] | None) -> dict[str, str] | None:
    """Signed links for the kinds a message has, or None when it has no pictures
    (or this server is not set up to serve them)."""
    if not kinds or not settings.images_enabled:
        return None
    base = settings.public_base_url.rstrip("/")
    secret = settings.signing_secret
    return {
        kind: f"{base}/media/{message_id}/{kind}.jpg?sig={sign(secret, message_id, kind)}"
        for kind in KINDS
        if kind in kinds
    }
