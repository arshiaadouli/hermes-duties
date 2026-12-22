import json
import os
import time
from pathlib import Path

import pytest
from PIL import Image

from app import images
from app.images import ImageError

from .conftest import register

PHONE = "http://phone.test:8002"
DEVICE = "device-aaaa-0001"


def make_jpeg(path: Path, size: tuple[int, int]) -> Path:
    """Noise compresses badly, so these files are as large as real camera frames."""
    Image.effect_noise(size, 80).convert("RGB").save(path, "JPEG", quality=95)
    return path


def make_event(root: Path, plate="1RS3CO", *, full=True, vehicle=True, plate_crop=True) -> Path:
    """An event folder like /mnt/anpr/entry/2026-12-08/15-16-47@510/."""
    event = root / "2026-12-08" / "15-16-47@510"
    event.mkdir(parents=True)
    if full:
        make_jpeg(event / f"{plate}.jpg", (2000, 1125))
    if vehicle:
        make_jpeg(event / f"{plate}.vehicleBody.jpg", (900, 600))
    if plate_crop:
        make_jpeg(event / f"{plate}.plate.jpg", (120, 40))
    return event


def post(client, **fields):
    return client.post("/messages", json={"title": "Entry", "body": "1RS3CO", **fields})


def path_of(url: str) -> str:
    return url.removeprefix(PHONE)


def size_of(path: Path) -> tuple[int, int]:
    with Image.open(path) as img:
        return img.size


# --- locate ---------------------------------------------------------------


def test_locate_accepts_any_of_the_event_files_or_the_folder(anpr_root):
    event = make_event(anpr_root)
    for name in ("1RS3CO.jpg", "1RS3CO.vehicleBody.jpg", "1RS3CO.plate.jpg"):
        assert images.locate(str(event / name), anpr_root) == images.Event(event, "1RS3CO")
    assert images.locate(str(event), anpr_root) == images.Event(event, None)


@pytest.mark.parametrize("path", ["relative/1RS3CO.jpg", "", "1RS3CO.jpg"])
def test_locate_rejects_relative_paths(anpr_root, path):
    with pytest.raises(ImageError, match="absolute"):
        images.locate(path, anpr_root)


def test_locate_rejects_paths_outside_the_entry_folder(anpr_root, tmp_path):
    event = make_event(anpr_root)
    outside = make_jpeg(tmp_path / "outside.jpg", (50, 50))
    for bad in (
        outside,
        Path("/etc/passwd"),
        event / ".." / ".." / ".." / "outside.jpg",  # lexically starts inside, ends outside
        anpr_root,  # the root itself is not an event
        Path(str(anpr_root) + "-sibling") / "x.jpg",  # shares the root's name as a prefix
    ):
        with pytest.raises(ImageError, match="inside"):
            images.locate(str(bad), anpr_root)


def test_locate_rejects_a_symlink_that_leaves_the_entry_folder(anpr_root, tmp_path):
    event = make_event(anpr_root)
    outside = make_jpeg(tmp_path / "outside.jpg", (50, 50))
    (event / "link.jpg").symlink_to(outside)
    with pytest.raises(ImageError, match="inside"):
        images.locate(str(event / "link.jpg"), anpr_root)


def test_locate_rejects_missing_and_non_jpeg_paths(anpr_root):
    event = make_event(anpr_root)
    (event / "notes.txt").write_text("x")
    for bad in (event / "nope.jpg", event / "notes.txt"):
        with pytest.raises(ImageError, match="not a .jpg"):
            images.locate(str(bad), anpr_root)


# --- ingest ---------------------------------------------------------------


def ingest(client, event_dir, stem="1RS3CO", message_id="665f0c0e9b1e8a1d2c3b4a59"):
    settings = client.app.state.settings
    return images.ingest(message_id, images.Event(event_dir, stem), settings), settings.media_dir / message_id


def test_ingest_makes_small_copies_of_the_three_pictures(picture_client, anpr_root):
    event = make_event(anpr_root)
    assert (event / "1RS3CO.jpg").stat().st_size > 1_000_000  # the original would not fit in a banner

    kinds, out = ingest(picture_client, event)

    assert kinds == ["banner", "detail", "plate"]
    assert (out / "banner.jpg").stat().st_size < 1_000_000
    assert max(size_of(out / "banner.jpg")) <= images.BANNER_MAX_PX
    assert max(size_of(out / "detail.jpg")) <= images.DETAIL_MAX_PX
    assert size_of(out / "banner.jpg")[0] / size_of(out / "banner.jpg")[1] == pytest.approx(900 / 600, rel=0.02)  # the vehicle crop
    assert size_of(out / "detail.jpg")[0] / size_of(out / "detail.jpg")[1] == pytest.approx(2000 / 1125, rel=0.02)  # the full frame
    assert (out / "plate.jpg").read_bytes() == (event / "1RS3CO.plate.jpg").read_bytes()
    assert not list(out.parent.glob(".*.tmp"))


def test_ingest_without_a_plate_crop(picture_client, anpr_root):
    event = make_event(anpr_root, plate="Unlicensed", plate_crop=False)
    kinds, out = ingest(picture_client, event, "Unlicensed")
    assert kinds == ["banner", "detail"]
    assert not (out / "plate.jpg").exists()


def test_ingest_finds_the_stem_when_given_the_folder(picture_client, anpr_root):
    event = make_event(anpr_root)
    kinds, _ = ingest(picture_client, event, stem=None)
    assert kinds == ["banner", "detail", "plate"]


def test_ingest_falls_back_to_the_full_frame_for_the_banner(picture_client, anpr_root):
    event = make_event(anpr_root, vehicle=False, plate_crop=False)
    kinds, out = ingest(picture_client, event)
    assert kinds == ["banner", "detail"]
    assert max(size_of(out / "banner.jpg")) <= images.BANNER_MAX_PX
    assert size_of(out / "banner.jpg")[0] / size_of(out / "banner.jpg")[1] == pytest.approx(2000 / 1125, rel=0.02)


def test_ingest_ignores_a_file_that_is_still_being_written(picture_client, anpr_root):
    event = make_event(anpr_root)
    full = event / "1RS3CO.jpg"
    full.write_bytes(full.read_bytes()[:50_000])  # cut off, as mid-write

    kinds, out = ingest(picture_client, event)

    assert kinds == ["banner", "detail", "plate"]
    assert max(size_of(out / "detail.jpg")) == 900  # made from the vehicle crop instead


def test_ingest_waits_for_files_that_arrive_late(picture_client, anpr_root):
    event = make_event(anpr_root, full=False, vehicle=False, plate_crop=False)
    settings = picture_client.app.state.settings.model_copy(update={"anpr_wait_seconds": 5.0})

    import threading

    def write_later():
        time.sleep(0.6)
        make_jpeg(event / "1RS3CO.jpg", (400, 300))
        make_jpeg(event / "1RS3CO.vehicleBody.jpg", (300, 200))

    writer = threading.Thread(target=write_later)
    writer.start()
    started = time.monotonic()
    kinds = images.ingest("665f0c0e9b1e8a1d2c3b4a59", images.Event(event, "1RS3CO"), settings)
    writer.join()

    assert kinds == ["banner", "detail"]
    assert 0.5 < time.monotonic() - started < 3  # waited for the files, not for the whole limit


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read any file")
def test_ingest_does_not_wait_for_a_file_it_may_not_read(picture_client, anpr_root, caplog):
    event = make_event(anpr_root)
    (event / "1RS3CO.vehicleBody.jpg").chmod(0o000)
    settings = picture_client.app.state.settings.model_copy(update={"anpr_wait_seconds": 5.0})

    started = time.monotonic()
    with caplog.at_level("WARNING", logger="app.images"):
        kinds = images.ingest("665f0c0e9b1e8a1d2c3b4a59", images.Event(event, "1RS3CO"), settings)

    assert kinds == ["banner", "detail", "plate"]
    assert time.monotonic() - started < 2  # did not sit out the 5 s limit
    assert "Not allowed to read" in caplog.text
    # The banner came from the full frame instead of the unreadable vehicle crop.
    out = settings.media_dir / "665f0c0e9b1e8a1d2c3b4a59"
    assert size_of(out / "banner.jpg")[0] / size_of(out / "banner.jpg")[1] == pytest.approx(2000 / 1125, rel=0.02)


def test_ingest_fails_cleanly_when_nothing_turns_up(picture_client, anpr_root):
    event = make_event(anpr_root, full=False, vehicle=False, plate_crop=False)
    settings = picture_client.app.state.settings
    with pytest.raises(ImageError, match="no pictures"):
        images.ingest("665f0c0e9b1e8a1d2c3b4a59", images.Event(event, "1RS3CO"), settings)
    assert not list(settings.media_dir.glob("*"))


def test_ingest_never_writes_under_the_entry_folder(picture_client, anpr_root):
    event = make_event(anpr_root)
    before = sorted(p.name for p in event.iterdir())
    ingest(picture_client, event)
    assert sorted(p.name for p in event.iterdir()) == before


# --- signed links and the sweep --------------------------------------------


def test_signatures_are_per_message_and_kind():
    sig = images.sign("s", "665f0c0e9b1e8a1d2c3b4a59", "banner")
    assert images.verify("s", "665f0c0e9b1e8a1d2c3b4a59", "banner", sig)
    assert not images.verify("s", "665f0c0e9b1e8a1d2c3b4a59", "detail", sig)
    assert not images.verify("s", "665f0c0e9b1e8a1d2c3b4a5a", "banner", sig)
    assert not images.verify("other", "665f0c0e9b1e8a1d2c3b4a59", "banner", sig)
    assert not images.verify("s", "665f0c0e9b1e8a1d2c3b4a59", "banner", "é")  # non-ASCII must not crash


def test_sweep_removes_only_old_folders(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    for folder in (old, new):
        folder.mkdir()
        (folder / "banner.jpg").write_bytes(b"x")
    ago = time.time() - 40 * 86400
    os.utime(old, (ago, ago))

    assert images.sweep(tmp_path, retention_days=30) == 1
    assert not old.exists() and new.exists()
    assert images.sweep(tmp_path / "missing", retention_days=30) == 0


# --- the API ---------------------------------------------------------------


def test_message_with_a_picture_is_stored_pushed_and_served(picture_client, fcm, anpr_root):
    register(picture_client, DEVICE, push_token="ta")
    event = make_event(anpr_root)

    r = post(picture_client, image_path=str(event / "1RS3CO.jpg"))

    assert r.status_code == 201
    urls = r.json()["images"]
    assert set(urls) == {"banner", "detail", "plate"}
    assert all(u.startswith(f"{PHONE}/media/{r.json()['id']}/") and "?sig=" in u for u in urls.values())
    assert "/mnt" not in json.dumps(r.json()) and str(anpr_root) not in json.dumps(r.json())

    notice, _ = fcm.calls[0]
    assert notice.images == urls and notice.image_url == urls["banner"]

    for kind, url in urls.items():
        got = picture_client.get(path_of(url))
        assert got.status_code == 200, kind
        assert got.headers["content-type"] == "image/jpeg"
        assert got.headers["cache-control"] == "public, max-age=31536000, immutable"
        assert got.content[:2] == b"\xff\xd8"
    assert len(picture_client.get(path_of(urls["banner"])).content) < 1_000_000

    history = picture_client.get("/messages").json()
    assert history[0]["images"] == urls


def test_event_folder_path_works_too(picture_client, anpr_root):
    event = make_event(anpr_root)
    assert set(post(picture_client, image_path=str(event)).json()["images"]) == {"banner", "detail", "plate"}


def test_message_without_a_plate_crop_has_no_plate_link(picture_client, anpr_root):
    event = make_event(anpr_root, plate="Unlicensed", plate_crop=False)
    urls = post(picture_client, image_path=str(event / "Unlicensed.jpg")).json()["images"]
    assert urls["banner"] and urls["detail"]
    assert urls["plate"] is None


def test_picture_links_need_a_correct_signature(picture_client, anpr_root):
    event = make_event(anpr_root)
    message = post(picture_client, image_path=str(event)).json()
    url = path_of(message["images"]["banner"])
    path, sig = url.split("?sig=")

    assert picture_client.get(path).status_code == 403  # no signature
    assert picture_client.get(path, params={"sig": sig[:-1] + ("0" if sig[-1] != "0" else "1")}).status_code == 403
    assert picture_client.get(path, params={"sig": "é"}).status_code == 403
    # A banner signature is no good for the detail picture.
    assert picture_client.get(path.replace("banner", "detail"), params={"sig": sig}).status_code == 403
    assert picture_client.get(path, params={"sig": sig}).status_code == 200


def test_media_route_rejects_odd_names_and_missing_files(picture_client):
    secret = picture_client.app.state.settings.media_secret
    missing = "665f0c0e9b1e8a1d2c3b4a59"
    ok_sig = images.sign(secret, missing, "banner")
    assert picture_client.get(f"/media/{missing}/banner.jpg", params={"sig": ok_sig}).status_code == 404
    assert picture_client.get(f"/media/{missing}/..%2Fx.jpg", params={"sig": ok_sig}).status_code in (404, 422)
    assert picture_client.get(f"/media/{missing}/other.jpg", params={"sig": ok_sig}).status_code == 422
    assert picture_client.get("/media/not-an-id/banner.jpg", params={"sig": ok_sig}).status_code == 422


def test_one_message_read_or_changed_by_id_keeps_its_picture_links(picture_client, anpr_root):
    post(picture_client, image_path=str(make_event(anpr_root)))
    listed = picture_client.get("/messages").json()[0]
    assert listed["images"]["banner"]
    one = f"/messages/{listed['id']}"
    r = picture_client.get(one)
    assert (r.status_code, r.json()) == (200, listed)
    r = picture_client.put(one, json={"title": "Changed"})
    assert (r.status_code, r.json()) == (200, listed | {"title": "Changed"})


def test_deleting_a_message_removes_its_pictures_and_no_others(picture_client, anpr_root):
    event = make_event(anpr_root)
    originals = sorted(p.name for p in event.iterdir())
    gone, kept = (post(picture_client, image_path=str(event)).json() for _ in range(2))
    media_dir = picture_client.app.state.settings.media_dir
    banner, kept_banner = (path_of(message["images"]["banner"]) for message in (gone, kept))
    assert (media_dir / gone["id"]).is_dir() and picture_client.get(banner).status_code == 200

    assert picture_client.delete(f"/messages/{gone['id']}").status_code == 204

    assert not (media_dir / gone["id"]).exists()
    assert picture_client.get(banner).status_code == 404  # the link is still signed right: the picture is gone
    # The other message's copies stay, and so do the camera's own files.
    assert (media_dir / kept["id"]).is_dir() and picture_client.get(kept_banner).status_code == 200
    assert sorted(p.name for p in event.iterdir()) == originals


@pytest.mark.parametrize(
    "path",
    ["/etc/passwd", "relative/x.jpg", "/mnt/anpr/entry/../../etc/passwd", "{root}/missing.jpg", "{root}"],
)
def test_bad_paths_are_refused_and_nothing_is_saved(picture_client, fcm, anpr_root, path):
    register(picture_client, DEVICE, push_token="ta")
    r = post(picture_client, image_path=path.format(root=anpr_root))
    assert r.status_code == 422
    assert picture_client.get("/messages").json() == []
    assert fcm.calls == []


def test_a_traversal_out_of_the_real_entry_folder_is_refused(picture_client, anpr_root, tmp_path):
    make_event(anpr_root)
    make_jpeg(tmp_path / "secret.jpg", (50, 50))
    r = post(picture_client, image_path=f"{anpr_root}/2026-12-08/../../secret.jpg")
    assert r.status_code == 422 and "inside" in r.json()["detail"]
    assert r.json()["detail"].count("/") == 0  # no path echoed back


def test_missing_files_cost_only_the_picture(picture_client, fcm, anpr_root):
    register(picture_client, DEVICE, push_token="ta")
    empty = anpr_root / "2026-12-08" / "15-16-47@510"
    empty.mkdir(parents=True)

    r = post(picture_client, image_path=str(empty))

    assert r.status_code == 201
    assert r.json()["images"] is None and r.json()["delivered"] == 1
    assert fcm.calls[0][0].images == {}
    assert picture_client.get("/messages").json()[0]["images"] is None


def test_message_without_image_path_is_unchanged(picture_client, fcm):
    register(picture_client, DEVICE, push_token="ta")
    r = post(picture_client)
    assert r.status_code == 201 and r.json()["images"] is None
    assert fcm.calls[0][0].images == {}


def test_image_path_is_refused_when_pictures_are_not_set_up(client, anpr_root):
    event = make_event(anpr_root)
    r = post(client, image_path=str(event))
    assert r.status_code == 422 and "PUBLIC_BASE_URL" in r.json()["detail"]
    assert client.get("/messages").json() == []


def test_the_api_key_signs_links_when_there_is_no_media_secret(test_settings, raw_db, fcm, apns, anpr_root, tmp_path):
    from fastapi.testclient import TestClient

    from app.main import create_app
    from app.push import Pusher

    settings = test_settings.model_copy(
        update={
            "anpr_entry_root": anpr_root,
            "media_dir": tmp_path / "media",
            "public_base_url": PHONE,
            "api_key": "the-api-key",
            "anpr_wait_seconds": 0.3,
        }
    )
    event = make_event(anpr_root)
    with TestClient(create_app(settings, pusher=Pusher(fcm=fcm, apns=apns))) as c:
        r = c.post("/messages", json={"title": "t", "image_path": str(event)}, headers={"X-API-Key": "the-api-key"})
        assert r.status_code == 201
        assert c.get(path_of(r.json()["images"]["banner"])).status_code == 200  # the phone sends no key
