# Push Notifications (FCM + APNs) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the WebSocket with push notifications, so messages show as system banners on Android (through FCM) and iPhone (through APNs) even when the app is closed.

**Architecture:**
- **Phone registration.** Each phone registers its native push token with `PUT /devices/{device_id}`.
- **Sending.** `POST /messages` saves the message, then hands one `PushNotice` to a `Pusher`. The `Pusher` sends Android targets to an FCM sender (`firebase-admin`) and iPhone targets to an APNs sender (`httpx2` over HTTP/2 with a `.p8` JWT).
- **The app.** It keeps `expo-notifications`, now with remote notifications on, and gets its token from `getDevicePushTokenAsync()`. It reloads `GET /messages` whenever it opens, a push arrives, or a banner is tapped.

**Tech Stack:**
- **Server:** FastAPI, async pymongo, pydantic-settings, `firebase-admin` 7.8, `httpx2[http2]` 2.18, `pyjwt[crypto]` 2.15, pytest.
- **App:** Expo SDK 58, `expo-notifications` 58.1, `expo-application` 58.1, `expo-dev-client`.

**Spec:** `docs/superpowers/specs/2026-12-07-push-notifications-design.md`. Read it before starting any task.

**No git:** the project is not a git repository, so there are no commit steps.

## Global Constraints

- **App ID:** `com.fuelzone.messagelistener`, used for `android.package`, `ios.bundleIdentifier` and `APNS_BUNDLE_ID`. One ID covers every build profile.
- **Android channel:** `messages`. The app creates it, and FCM `android.notification.channel_id` and the `expo-notifications` `defaultChannel` both use it.
- **Messages are saved before any push.** `POST /messages` always returns 201, whatever the push services do.
- **Token removal:** only on FCM `UnregisteredError` or an APNs HTTP 410. Every other error is logged, and the token is kept.
- **Push credentials** never go in `mobile/`. They live in `server/secrets/`, which is gitignored.
- **Startup:** the server starts with FCM, APNs, both or neither configured. A missing or broken service is logged once and skipped.
- **Banner body:** at most `BANNER_BODY_MAX_BYTES = 1000` bytes of UTF-8, ending with `…` when shortened. The full text stays in `GET /messages`.
- **Timeouts:** each push-service request times out after 10 s.
- **Expo packages:** install only with `npx expo install`. Never create `mobile/ios` or `mobile/android`.
- **Server tests** never contact Google or Apple. Senders are faked or use `httpx2.MockTransport`.
- **Async tests:** pytest-asyncio is not installed. Test async code from sync tests with `asyncio.run(...)`.

## Review Focus

1. **A phone re-registers a new token while a send using its old token is in flight**, and the old token comes back "unregistered". The new token must survive. Pinned in Task 5 (`test_dead_token_cleanup_spares_a_token_replaced_mid_send`).
2. **A long body made of multi-byte characters** (emoji, accents). The shortened banner must be valid text of at most 1000 bytes, with no broken character. Pinned in Task 1 (`test_shorten_for_banner_never_splits_a_character`).
3. **One push service throws**, for example on a network outage or bad credentials. Only that platform's targets fail, and the other platform still delivers. Pinned in Task 1 (`test_sender_exception_fails_only_its_platform`).
4. **A broadcast when no device has a token, or no service is configured.** It must return 201 with `delivered == 0`. Pinned in Task 5 (`test_unconfigured_server_still_saves_and_reports`).
5. **A user who denied permission turns notifications on in Settings and returns to the app.** The app must register its token on the next foreground. Pinned in Task 6 as manual check 6c, because the app has no JS test runner.

---

### Task 1: Push types and the platform router

**Files:**
- Create: `server/app/push.py`
- Test: `server/tests/test_push.py`

**Interfaces:**
- Produces (in `app/push.py`):
  - `Platform = Literal["android", "ios"]`
  - `ApnsEnvironment = Literal["development", "production"]`
  - `@dataclass(frozen=True) class PushTarget: device_id: str; platform: Platform; token: str; apns_environment: ApnsEnvironment | None = None`
  - `@dataclass(frozen=True) class PushNotice: message_id: str; title: str; body: str`
  - `class PushResult(StrEnum): ACCEPTED = "accepted"; TOKEN_DEAD = "token_dead"; FAILED = "failed"; SKIPPED = "skipped"`
  - `class PushSender(Protocol): async def send(self, notice: PushNotice, targets: Sequence[PushTarget]) -> list[PushResult]; async def aclose(self) -> None`
  - `BANNER_BODY_MAX_BYTES = 1000`
  - `def shorten_for_banner(text: str, max_bytes: int = BANNER_BODY_MAX_BYTES) -> str`
  - `class Pusher: __init__(self, fcm: PushSender | None = None, apns: PushSender | None = None)`, with properties `fcm_enabled: bool` and `apns_enabled: bool`, `async send(notice, targets) -> list[PushResult]` (results in the same order as `targets`), and `async aclose()`.

- [ ] **Step 1: Write the failing tests** in `server/tests/test_push.py`. Put a small `RecordingSender` in the test file: it records `(notice, targets)`, returns `ACCEPTED` for each target, and can be set to raise.

```python
def test_routes_by_platform_and_keeps_order():
    # targets = [ios1, android1, ios2]
    results = asyncio.run(Pusher(fcm=fcm, apns=apns).send(NOTICE, targets))
    assert results == [PushResult.ACCEPTED] * 3
    assert [t.token for t in fcm.calls[0][1]] == ["a1"]
    assert [t.token for t in apns.calls[0][1]] == ["i1", "i2"]

def test_missing_sender_skips_its_platform():
    results = asyncio.run(Pusher(fcm=fcm).send(NOTICE, [ios1, android1]))
    assert results == [PushResult.SKIPPED, PushResult.ACCEPTED]

def test_sender_exception_fails_only_its_platform():
    apns.raise_with = RuntimeError("network down")
    results = asyncio.run(Pusher(fcm=fcm, apns=apns).send(NOTICE, [ios1, android1]))
    assert results == [PushResult.FAILED, PushResult.ACCEPTED]

def test_no_targets_sends_nothing():
    assert asyncio.run(Pusher(fcm=fcm, apns=apns).send(NOTICE, [])) == []
    assert fcm.calls == [] and apns.calls == []

def test_enabled_flags():
    assert (Pusher(fcm=fcm).fcm_enabled, Pusher(fcm=fcm).apns_enabled) == (True, False)

def test_shorten_for_banner_keeps_short_text():
    assert shorten_for_banner("hello") == "hello"

def test_shorten_for_banner_cuts_long_text():
    out = shorten_for_banner("x" * 4000)
    assert len(out.encode()) <= 1000 and out.endswith("…")

def test_shorten_for_banner_never_splits_a_character():
    out = shorten_for_banner("é🙂" * 1000)
    assert len(out.encode("utf-8")) <= 1000 and out.endswith("…")
    out.encode("utf-8")  # valid text: no lone surrogates or broken characters
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `cd server && .venv/Scripts/python -m pytest tests/test_push.py -v`
Expected: the tests fail with `ModuleNotFoundError: No module named 'app.push'`.

- [ ] **Step 3: Implement `app/push.py`** with the interfaces above.
  - `Pusher.send` groups targets by platform and calls each configured sender once, with `asyncio.gather(..., return_exceptions=True)`. When a sender raises, its targets become `FAILED` (log with `logger.exception`). A platform with no sender gets `SKIPPED`. Results are written back in the original target order.
  - `shorten_for_banner` cuts at a character boundary so that the result, including `…` (3 bytes), fits in `max_bytes`.

- [ ] **Step 4: Run the tests and confirm they pass**

Run: `cd server && .venv/Scripts/python -m pytest tests/test_push.py -v`
Expected: all pass.

---

### Task 2: FCM sender (Android)

**Files:**
- Modify: `server/requirements.txt`. Add `firebase-admin>=7.8`, `httpx2[http2]>=2.18` and `pyjwt[crypto]>=2.15` here; Task 3 uses the last two.
- Create: `server/app/push_fcm.py`
- Test: `server/tests/test_push_fcm.py`

**Interfaces:**
- Consumes: `PushNotice`, `PushTarget`, `PushResult` from Task 1.
- Produces (in `app/push_fcm.py`):
  - `FCM_CHANNEL_ID = "messages"` and `FCM_BATCH_SIZE = 500`
  - `def fcm_message(notice: PushNotice, token: str) -> firebase_admin.messaging.Message`
  - `def fcm_result(response) -> PushResult`. It reads `response.success` and `response.exception`.
  - `class FcmSender` (implements `PushSender`):
    - `__init__(self, app: firebase_admin.App)`;
    - `@classmethod from_service_account(cls, path: Path, timeout_seconds: float = 10) -> "FcmSender"`;
    - `async send(...)`;
    - `async aclose()`.

- [ ] **Step 1: Install the dependencies**

Run: `cd server && .venv/Scripts/python -m pip install -r requirements-dev.txt`
Then: `.venv/Scripts/python -c "from firebase_admin import messaging; print(hasattr(messaging, 'send_each_async'))"`
Expected: `True`. If it prints `False`, Step 4 runs `messaging.send_each` in `asyncio.to_thread` instead.

- [ ] **Step 2: Write the failing tests**

```python
def test_fcm_message_fields():
    m = fcm_message(PushNotice("665f0c0e9b1e8a1d2c3b4a59", "Hi", "There"), "tok")
    assert m.token == "tok"
    assert (m.notification.title, m.notification.body) == ("Hi", "There")
    assert m.android.priority == "high"
    assert m.android.notification.channel_id == "messages"
    assert m.android.notification.tag == "665f0c0e9b1e8a1d2c3b4a59"
    assert m.data == {"message_id": "665f0c0e9b1e8a1d2c3b4a59"}

@pytest.mark.parametrize("exc, expected", [
    (None, PushResult.ACCEPTED),
    (messaging.UnregisteredError("gone"), PushResult.TOKEN_DEAD),
    (messaging.SenderIdMismatchError("wrong project"), PushResult.FAILED),
    (exceptions.InvalidArgumentError("bad"), PushResult.FAILED),
])
def test_fcm_result(exc, expected):
    assert fcm_result(SimpleNamespace(success=exc is None, exception=exc)) == expected

def test_send_batches_by_500_and_keeps_order(monkeypatch):
    # monkeypatch messaging.send_each_async with a fake that records len(messages)
    # and returns SimpleNamespace(responses=[SimpleNamespace(success=True, exception=None)] * len(messages))
    results = asyncio.run(FcmSender(app=object()).send(NOTICE, [android_target(i) for i in range(501)]))
    assert batch_sizes == [500, 1]
    assert results == [PushResult.ACCEPTED] * 501
```

If an error class's constructor needs different arguments in 7.8, build it the way the installed version requires. Keep the mapping the test asserts.

- [ ] **Step 3: Run the tests and confirm they fail**

Run: `cd server && .venv/Scripts/python -m pytest tests/test_push_fcm.py -v`
Expected: the tests fail with `ModuleNotFoundError: No module named 'app.push_fcm'`.

- [ ] **Step 4: Implement `app/push_fcm.py`**
  - `fcm_message` builds a notification message with `android=AndroidConfig(priority="high", notification=AndroidNotification(channel_id=FCM_CHANNEL_ID, tag=notice.message_id))` and `data={"message_id": notice.message_id}`.
  - `send` chunks the targets by `FCM_BATCH_SIZE` and calls `messaging.send_each_async(messages, app=self._app)`.
  - `from_service_account` calls `firebase_admin.initialize_app(credentials.Certificate(path), {"httpTimeout": timeout_seconds}, name="messagelistener-fcm")`.
  - `aclose` calls `firebase_admin.delete_app`.

- [ ] **Step 5: Run the tests and confirm they pass**

Run: `cd server && .venv/Scripts/python -m pytest tests/test_push_fcm.py -v`
Expected: all pass.

---

### Task 3: APNs sender (iPhone)

**Files:**
- Create: `server/app/push_apns.py`
- Test: `server/tests/test_push_apns.py`

**Interfaces:**
- Consumes: Task 1 types, plus `httpx2` and `jwt` (installed in Task 2).
- Produces (in `app/push_apns.py`):
  - `APNS_HOSTS = {"production": "https://api.push.apple.com", "development": "https://api.sandbox.push.apple.com"}`
  - `TOKEN_LIFETIME_SECONDS = 50 * 60`
  - `def apns_payload(notice: PushNotice) -> dict`
  - `class ApnsSender` (implements `PushSender`):
    - `__init__(self, key_pem: str, key_id: str, team_id: str, bundle_id: str, *, client: httpx2.AsyncClient | None = None, timeout_seconds: float = 10)`. Without a `client`, it makes `httpx2.AsyncClient(http2=True, timeout=timeout_seconds)`.
    - `def auth_token(self) -> str`
    - `async send(...)`
    - `async aclose()`

- [ ] **Step 1: Write the failing tests.**
  - Make a P-256 key in a fixture with `cryptography` (`ec.generate_private_key(ec.SECP256R1())`, PEM / PKCS8).
  - Capture requests with `httpx2.MockTransport(handler)` and pass `client=httpx2.AsyncClient(transport=...)`.

```python
def test_posts_alert_to_production_when_environment_unknown(key):
    results = asyncio.run(sender.send(NOTICE, [ios_target(token="abc", env=None)]))
    assert results == [PushResult.ACCEPTED]
    req = captured[0]
    assert str(req.url) == "https://api.push.apple.com/3/device/abc"
    assert req.headers["apns-topic"] == "com.fuelzone.messagelistener"
    assert req.headers["apns-push-type"] == "alert"
    assert req.headers["apns-priority"] == "10"
    assert req.headers["apns-collapse-id"] == NOTICE.message_id
    assert json.loads(req.content) == {
        "aps": {"alert": {"title": NOTICE.title, "body": NOTICE.body}, "sound": "default"},
        "message_id": NOTICE.message_id,
    }
    token = req.headers["authorization"].removeprefix("bearer ")
    assert jwt.get_unverified_header(token)["kid"] == "KEYID12345"
    assert jwt.decode(token, public_pem, algorithms=["ES256"])["iss"] == "TEAMID1234"

def test_development_tokens_go_to_sandbox(key):
    asyncio.run(sender.send(NOTICE, [ios_target(env="development")]))
    assert captured[0].url.host == "api.sandbox.push.apple.com"

@pytest.mark.parametrize("status, body, expected", [
    (200, b"", PushResult.ACCEPTED),
    (410, b'{"reason":"Unregistered"}', PushResult.TOKEN_DEAD),
    (400, b'{"reason":"BadDeviceToken"}', PushResult.FAILED),
    (403, b'{"reason":"InvalidProviderToken"}', PushResult.FAILED),
])
def test_status_mapping(status, body, expected): ...

def test_transport_error_is_failed(key):  # the handler raises httpx2.ConnectError
    assert asyncio.run(sender.send(NOTICE, [ios_target()])) == [PushResult.FAILED]

def test_auth_token_is_reused_then_renewed(key, monkeypatch):
    # patch the clock app/push_apns.py reads (time.time)
    first = sender.auth_token(); assert sender.auth_token() == first
    advance(TOKEN_LIFETIME_SECONDS + 1); assert sender.auth_token() != first
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `cd server && .venv/Scripts/python -m pytest tests/test_push_apns.py -v`
Expected: the tests fail with `ModuleNotFoundError: No module named 'app.push_apns'`.

- [ ] **Step 3: Implement `app/push_apns.py`**
  - **The JWT.** `jwt.encode({"iss": team_id, "iat": int(time.time())}, key_pem, algorithm="ES256", headers={"kid": key_id})`. Cache it, and reuse it until `TOKEN_LIFETIME_SECONDS` have passed.
  - **Sending.** Send one `POST {host}/3/device/{token}` per target, concurrently with `asyncio.gather`. `host` is `APNS_HOSTS[target.apns_environment or "production"]`. Set the headers from the test.
  - **Results.** 200 → `ACCEPTED`. 410 → `TOKEN_DEAD`. Any other status, or any `httpx2.HTTPError`, → `FAILED`. Log a warning with the device ID, the status and the `reason`.

- [ ] **Step 4: Run the tests and confirm they pass**

Run: `cd server && .venv/Scripts/python -m pytest tests/test_push_apns.py -v`
Expected: all pass.

---

### Task 4: Device registration, `GET /devices`, and WebSocket removal

**Files:**
- Create: `server/app/devices.py`
- Modify: `server/app/models.py`, `server/app/main.py`
- Delete: `server/app/hub.py`
- Modify: `server/tests/conftest.py`, `server/tests/test_api.py`. Remove the three WebSocket tests and update the `/devices` part of `test_api_key_protects_sending_but_not_reading`.
- Test: `server/tests/test_devices.py`

**Interfaces:**
- Consumes: `PushTarget` from Task 1.
- Produces:
  - In `app/models.py`:
    - `class DeviceRegistration(BaseModel): platform: Literal["android", "ios"]; push_token: str | None = Field(default=None, min_length=1, max_length=4096); apns_environment: Literal["development", "production"] | None = None`
    - `Device`: `id: str`, `platform: str | None`, `can_push: bool`, `first_seen: datetime`, `last_seen: datetime`. The `online` field is removed.
  - In `app/devices.py`:
    - `async def register_device(db, device_id: str, reg: DeviceRegistration) -> Device`
    - `async def push_targets(db, device_id: str | None) -> list[PushTarget]`
    - `async def forget_token(db, device_id: str, token: str) -> None`
    - `def to_device(doc: dict) -> Device`
  - Route: `PUT /devices/{device_id}` (no API key). It returns `Device`.
  - The `devices` collection index: `create_index("push_token", partialFilterExpression={"push_token": {"$type": "string"}})`, created in `lifespan`.

- [ ] **Step 1: Write the failing tests.**
  - **Shared helper:** put `register(client, device_id, platform="android", **fields)` in `tests/test_devices.py`. It sends a PUT with `{"platform": platform, **fields}`, so leaving out `push_token` omits the key.

```python
def test_register_stores_device_and_lists_it(client):
    r = register(client, A, push_token="tok-a")
    assert r.status_code == 200
    assert r.json()["id"] == A and r.json()["can_push"] is True and r.json()["platform"] == "android"
    assert "push_token" not in r.json()
    listed = {d["id"]: d for d in client.get("/devices").json()}
    assert listed[A]["can_push"] is True and "push_token" not in listed[A] and "online" not in listed[A]

def test_register_again_moves_last_seen_keeps_first_seen(client): ...

def test_null_token_clears_and_omitted_token_keeps(client):
    register(client, A, push_token="tok-a")
    assert register(client, A).json()["can_push"] is True          # left out: keep
    assert register(client, A, push_token=None).json()["can_push"] is False  # null: clear

def test_token_moves_to_the_device_that_registered_it_last(client):
    register(client, A, push_token="same"); register(client, B, push_token="same")
    listed = {d["id"]: d for d in client.get("/devices").json()}
    assert (listed[A]["can_push"], listed[B]["can_push"]) == (False, True)

def test_ios_registration_stores_apns_environment(client, raw_db):
    register(client, A, platform="ios", push_token="t", apns_environment="development")
    assert raw_db.devices.find_one({"_id": A})["apns_environment"] == "development"

@pytest.mark.parametrize("path_id, body", [
    ("bad id!", {"platform": "android"}),
    (A, {"platform": "web"}),
    (A, {"platform": "android", "push_token": ""}),
    (A, {"platform": "android", "push_token": "x" * 4097}),
    (A, {"platform": "ios", "apns_environment": "staging"}),
])
def test_register_validation(client, path_id, body):
    assert client.put(f"/devices/{path_id}", json=body).status_code == 422

def test_registration_needs_no_api_key(secured_client):
    assert register(secured_client, A, push_token="t").status_code == 200

def test_websocket_route_is_gone(client):
    assert client.get("/ws").status_code == 404
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `cd server && .venv/Scripts/python -m pytest tests/test_devices.py -v`
Expected: the tests fail with 405 or 404 on `PUT /devices/...` and `ImportError` for `app.devices`.

- [ ] **Step 3: Implement the changes.**
  - **`register_device`:**
    - when the token is a string, first `$unset` it on any other device;
    - then `find_one_and_update(..., upsert=True, return_document=ReturnDocument.AFTER)`, setting `platform`, `apns_environment` and `last_seen` and setting `first_seen` on insert;
    - set `push_token` only when the field was sent (`"push_token" in reg.model_fields_set`): `$set` for a string and `$unset` for null.
  - **`forget_token`:** `update_one({"_id": device_id, "push_token": token}, {"$unset": {"push_token": ""}})`. It only touches the record if it still holds that token.
  - **`push_targets`:** `{"push_token": {"$type": "string"}}`, plus `_id` when a `device_id` is given.
  - **WebSocket removal:** delete `/ws`, `touch_device`, `get_hub`/`Hub`, `app.state.hub` and `app/hub.py`.

- [ ] **Step 4: Run the whole suite and confirm it passes**

Run: `cd server && .venv/Scripts/python -m pytest -v`
Expected: all pass, with no WebSocket tests left.

---

### Task 5: Pushing on `POST /messages`, configuration, `/health`, `send.py`

**Files:**
- Modify: `server/app/config.py`, `server/app/push.py` (add `Pusher.from_settings`), `server/app/main.py`, `server/app/models.py` (the `SentMessage.delivered` description), `server/send.py`
- Modify: `server/tests/conftest.py`, and `test_health` in `server/tests/test_api.py` for the new `/health` body.
- Test: `server/tests/test_sending.py`

**Interfaces:**
- Consumes: `Pusher`, `PushNotice`, `PushResult`, `shorten_for_banner` (Task 1); `FcmSender.from_service_account` (Task 2); `ApnsSender` (Task 3); `push_targets` and `forget_token` (Task 4).
- Produces:
  - **`Settings`** gains `firebase_credentials: Path | None = None`, `apns_key_file: Path | None = None`, `apns_key_id: str | None = None`, `apns_team_id: str | None = None` and `apns_bundle_id: str | None = None`. A relative path is resolved against `server/` (the folder that holds `.env`).
  - **`@classmethod Pusher.from_settings(cls, settings) -> Pusher`.** It builds each sender whose settings are all present, logs one warning per missing service, and logs the error for a credential file that fails to load, then continues without that service.
  - **`create_app(settings: Settings | None = None, pusher: Pusher | None = None) -> FastAPI`.** `lifespan` uses the `pusher` it is given, or `Pusher.from_settings(settings)`, stores it on `app.state.pusher`, and awaits `pusher.aclose()` on shutdown.
  - **`GET /health`** returns `{"status": "ok", "fcm": bool, "apns": bool}`.

- [ ] **Step 1: Write the fixtures and the failing tests.**
  - **Shared helper:** reuse `register` from Task 4 by moving it into conftest as a plain function.
  - **Fake senders:** add `fcm` and `apns` fixtures to conftest. They are session-scoped `FakeSender`s with `.calls: list[tuple[PushNotice, list[PushTarget]]]`, a `.results_by_token: dict[str, PushResult]` (missing tokens get `ACCEPTED`), an optional `.during_send` callback that runs before returning, and `.reset()`. The autouse `clean` fixture resets them.
  - **Clients:** `client` and `secured_client` become `create_app(settings, pusher=Pusher(fcm=fcm, apns=apns))`. Add an `unconfigured_client` fixture with `pusher=Pusher()`.

```python
def test_broadcast_pushes_to_every_device_with_a_token(client, fcm, apns):
    register(client, A, push_token="ta"); register(client, B, platform="ios", push_token="tb")
    register(client, C, push_token=None)
    sent = send(client, "Hello", "World").json()
    assert sent["delivered"] == 2
    notice, targets = fcm.calls[0]
    assert (notice.message_id, notice.title, notice.body) == (sent["id"], "Hello", "World")
    assert [t.token for t in targets] == ["ta"] and [t.token for t in apns.calls[0][1]] == ["tb"]

def test_targeted_send_pushes_only_to_that_device(client, fcm, apns): ...  # delivered == 1, apns.calls == []

def test_targeted_send_to_device_without_token_delivers_zero(client, fcm):
    assert send(client, device_id=new_device()).json()["delivered"] == 0 and fcm.calls == []

def test_dead_token_is_forgotten_other_failures_are_kept(client, fcm):
    register(client, A, push_token="dead"); register(client, B, push_token="flaky")
    fcm.results_by_token = {"dead": PushResult.TOKEN_DEAD, "flaky": PushResult.FAILED}
    assert send(client).json()["delivered"] == 0
    listed = {d["id"]: d for d in client.get("/devices").json()}
    assert (listed[A]["can_push"], listed[B]["can_push"]) == (False, True)

def test_dead_token_cleanup_spares_a_token_replaced_mid_send(client, fcm, raw_db):
    register(client, A, push_token="old")
    fcm.results_by_token = {"old": PushResult.TOKEN_DEAD}
    fcm.during_send = lambda: raw_db.devices.update_one({"_id": A}, {"$set": {"push_token": "new"}})
    send(client)
    assert raw_db.devices.find_one({"_id": A})["push_token"] == "new"

def test_message_is_saved_even_when_every_push_fails(client, fcm):
    register(client, A, push_token="t"); fcm.results_by_token = {"t": PushResult.FAILED}
    r = send(client, "kept")
    assert r.status_code == 201 and client.get("/messages").json()[0]["title"] == "kept"

def test_long_body_is_shortened_in_push_but_not_in_history(client, fcm):
    register(client, A, push_token="t")
    send(client, body="é" * 4000)
    assert len(fcm.calls[0][0].body.encode()) <= 1000 and fcm.calls[0][0].body.endswith("…")
    assert client.get("/messages").json()[0]["body"] == "é" * 4000

def test_health_reports_push_services(client):
    assert client.get("/health").json() == {"status": "ok", "fcm": True, "apns": True}

def test_unconfigured_server_still_saves_and_reports(unconfigured_client):  # fixture: pusher=Pusher()
    register(unconfigured_client, A, push_token="t")
    r = send(unconfigured_client)
    assert r.status_code == 201 and r.json()["delivered"] == 0
    assert unconfigured_client.get("/health").json() == {"status": "ok", "fcm": False, "apns": False}

def test_from_settings_without_credentials_has_no_senders(test_settings):
    p = Pusher.from_settings(test_settings.model_copy(update={
        "firebase_credentials": None, "apns_key_file": None}))
    assert (p.fcm_enabled, p.apns_enabled) == (False, False)

def test_from_settings_survives_a_missing_credential_file(test_settings, tmp_path):
    p = Pusher.from_settings(test_settings.model_copy(update={
        "firebase_credentials": tmp_path / "missing.json"}))
    assert p.fcm_enabled is False
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `cd server && .venv/Scripts/python -m pytest tests/test_sending.py -v`
Expected: the tests fail. Nothing is pushed yet, so the fakes record no calls; `create_app` does not accept `pusher`; and `/health` has no flags.

- [ ] **Step 3: Implement the changes.** `send_message` does the following:
  1. insert the message;
  2. call `push_targets(db, msg.device_id)`;
  3. build `PushNotice(message.id, message.title, shorten_for_banner(message.body))` and call `await pusher.send(...)`;
  4. call `forget_token` for each `TOKEN_DEAD`;
  5. set `delivered` to the number of `ACCEPTED` results.

  Also:
  - `send.py` prints `Sent: <id> (pushed to <n> device(s))`, and its module docstring drops the "on reconnect" wording.

- [ ] **Step 4: Run the whole suite and confirm it passes**

Run: `cd server && .venv/Scripts/python -m pytest -v`
Expected: all pass.

- [ ] **Step 5: Smoke-test the real startup without credentials.** In one terminal: `cd server && .venv/Scripts/uvicorn app.main:app --port 8000`. In another: `curl http://localhost:8000/health`.
Expected: the server starts, it logs one "not configured" warning each for FCM and APNs, and `/health` returns `{"status":"ok","fcm":false,"apns":false}`. Stop the server.

---

### Task 6: The app (registration, status, refresh)

**Files:**
- Modify: `mobile/package.json` (through `npx expo install expo-dev-client expo-application`), `mobile/app.json`, `mobile/eas.json`, `mobile/src/notifications.js`, `mobile/src/api.js`, `mobile/App.js`
- Create: `mobile/src/registration.js`

**Interfaces:**
- Consumes: `PUT /devices/{device_id}` from Task 4. Body: `{platform, push_token?, apns_environment}`.
- Produces:
  - **`src/notifications.js`:**
    - `setNotificationHandler` stays as it is.
    - `setupNotifications(): Promise<void>` creates the `messages` channel and asks for permission (the same job as today).
    - `getPushRegistration(): Promise<{state: 'on' | 'off' | 'expo-go' | 'error', pushToken?: string | null, apnsEnvironment: 'development' | 'production' | null}>`. Its rules:
      - `expo-go` when `Constants.executionEnvironment === ExecutionEnvironment.StoreClient`, with `pushToken: null`;
      - `off` when permission is not granted, with `pushToken: null`;
      - `on` with `pushToken = (await getDevicePushTokenAsync()).data`;
      - `error` when that call throws, with `pushToken` left undefined so the server keeps the stored token;
      - on iOS, `apnsEnvironment` comes from `Application.getIosPushNotificationServiceEnvironmentAsync()`; otherwise it is null.
    - `addPushTokenChangeListener(callback: (token: string) => void): {remove(): void}`.
    - `displayMessage` is deleted.
  - **`src/api.js`:** `registerDevice(deviceId, {platform, pushToken, apnsEnvironment}): Promise<void>`. It sends a `PUT`, leaves `push_token` out when `pushToken === undefined`, and throws on a network error or a non-2xx response. `openMessageSocket` is deleted, and `fetchMessages` stays.
  - **`src/registration.js`:** `startRegistration(deviceId, {onStatus, onRegistered}): {refresh(): void, stop(): void}`.
    - `onStatus` receives `'starting' | 'on' | 'off' | 'expo-go' | 'error' | 'offline'`.
    - Each attempt calls `getPushRegistration()` then `registerDevice(...)`. After a successful PUT it reports `state` and calls `onRegistered()`.
    - When the PUT fails it reports `'offline'` and retries after 1 s, 2 s, 4 s and so on, up to 30 s.
    - `refresh()` resets the backoff and tries now. A token change also triggers `refresh()`.

- [ ] **Step 1: Read the SDK 58 docs** for `expo-notifications`, `expo-application`, `expo-dev-client` and `expo-constants`. Start from `https://docs.expo.dev/versions/v58.0.0/`, as `mobile/AGENTS.md` requires. Confirm that the names in the Interfaces block exist, as they do in the installed `node_modules`.

- [ ] **Step 2: Install the packages.**
Run: `cd mobile && npx expo install expo-dev-client expo-application`
Expected: both appear in `package.json` with `~58.x` versions.

- [ ] **Step 3: Change the config.**
  - **`app.json`:**
    - `ios.bundleIdentifier` and `android.package` set to `com.fuelzone.messagelistener`;
    - `android.googleServicesFile: "./google-services.json"`;
    - the `expo-notifications` plugin set to `{"enableRemoteNotifications": true, "defaultChannel": "messages"}`, plus `"icon": "./assets/android-icon-monochrome.png"` only if that image is a white-on-transparent silhouette;
    - everything else is kept.
  - **`eas.json`:** add `"development": {"developmentClient": true, "distribution": "internal", "android": {"buildType": "apk"}}`.

- [ ] **Step 4: Implement `notifications.js`, `api.js` and `registration.js`** to match the Interfaces block.

- [ ] **Step 5: Rewire `App.js`.**
  - Remove the socket code.
  - On mount, call `setupNotifications()` and then `getDeviceId()`, unless `SERVER_URL` is empty, which shows `unconfigured`. Then call `startRegistration(id, {onStatus: setStatus, onRegistered: () => loadHistory(id)})`.
  - Call `registration.refresh()` when `AppState` becomes `active`.
  - Call `loadHistory(id)` from `addNotificationReceivedListener` and from `addNotificationResponseReceivedListener`.
  - Give the `FlatList` `refreshing`/`onRefresh` that calls `loadHistory`.
  - Clean up every subscription when the component unmounts.
  - Use this exact status text, with a green dot only for `on`:

```js
const STATUS_TEXT = {
  starting: 'Starting…',
  on: 'Notifications on',
  off: 'Notifications are off. Allow them in Settings',
  'expo-go': 'Push needs the installed app, not Expo Go',
  error: "Couldn't turn on notifications. Reopen the app to try again",
  offline: "Can't reach the server, retrying…",
  unconfigured: 'No server set',
};
```

- [ ] **Step 6: Run the static checks.**
Run: `cd mobile && npx expo-doctor`
Expected: no failed checks. A warning that `google-services.json` doesn't exist yet is acceptable; write down its exact text for Task 7.
Run: `npx expo export --platform android --platform ios --output-dir "C:/Users/OPA/AppData/Local/Temp/claude/s/851449891882/scratchpad/export"`
Expected: both bundles compile without errors.

- [ ] **Step 7: Manual checks on a phone, done by the user** once Firebase is set up as RUN_APP.md describes. Leave these as a checklist in the handoff message:
  - **6a.** Android development build, with the app open, in the background, and swiped away: a banner appears each time. Tapping it shows the message in the list.
  - **6b.** In Expo Go, the app shows the history and "Push needs the installed app, not Expo Go".
  - **6c.** Deny permission, then turn it on in Settings and return to the app. The status becomes "Notifications on" and `GET /devices` shows `can_push: true`.
  - **6d.** iPhone after the Apple setup: same as 6a.

---

### Task 7: Docs, settings example, ignores

**Files:**
- Modify: `README.md`, `RUN_APP.md`, `mobile/AGENTS.md`, `server/.env.example`, `server/.gitignore`

**Interfaces:**
- Consumes: the setting names from Task 5, the routes from Tasks 4 and 5, the status text and the `development` profile from Task 6.

- [ ] **Step 1: Update `server/.env.example` and `server/.gitignore`.**
  - `.env.example`: add `FIREBASE_CREDENTIALS=secrets/firebase-service-account.json` and `APNS_KEY_FILE=secrets/AuthKey_XXXXXXXXXX.p8`, plus empty `APNS_KEY_ID=` and `APNS_TEAM_ID=` and `APNS_BUNDLE_ID=com.fuelzone.messagelistener`, each with a one-line comment.
  - `.gitignore`: add `secrets/`.

- [ ] **Step 2: Rewrite `README.md`** where it describes the old system:
  - the intro ("No Firebase" goes);
  - the flow diagram, using the spec's;
  - "Limits without a push service", which becomes "What can still stop a banner": an Android force-stop, notifications turned off, and OEM battery savers delaying delivery;
  - the settings table, with the new variables;
  - the API table: `PUT /devices/{device_id}`; `delivered` = "devices FCM or APNs accepted the push for"; `GET /devices` with `can_push`; `/health` flags; no `/ws`;
  - the one-worker note, which is removed;
  - the file table: `registration.js`, and the new roles of `api.js` and `notifications.js`;
  - the "runs in Expo Go" paragraph, which points to the development build instead.

- [ ] **Step 3: Rewrite `RUN_APP.md`** in this order:
  1. tools;
  2. packages;
  3. **one-time Firebase setup:**
     - register `com.fuelzone.messagelistener` under Certificates, Identifiers & Profiles → Identifiers in the Apple Developer account first, which reserves it (if it's taken, stop and pick another ID everywhere);
     - create the Firebase project;
     - add an Android app with that package name;
     - download `google-services.json` to `mobile/`;
     - Project settings → Service accounts → Generate new private key → save it as `server/secrets/firebase-service-account.json`;
     - set `FIREBASE_CREDENTIALS`;
  4. start the server and check `/health` shows `"fcm": true`;
  5. **build and install the development build** (`npx eas-cli@latest build --platform android --profile development`), with the Android application-ID prompt now answered by `app.json`;
  6. start Expo (`npx expo start`) and open the project in the installed app;
  7. the server address (keep the existing section);
  8. check that it works, with the app open, in the background and swiped away;
  9. the standalone `preview` build;
  10. **Add iPhone push** (for later):
      - create an APNs key (Keys → + → Apple Push Notifications service), download the `.p8` once to `server/secrets/`, and set `APNS_KEY_FILE`, `APNS_KEY_ID` and `APNS_TEAM_ID` (from Membership details) and `APNS_BUNDLE_ID`;
      - run `npx eas-cli@latest device:create`, then `build --platform ios --profile development`;
      - check `/health` shows `"apns": true`;
  11. troubleshooting:
      - drop the WebSocket and "closed app" rows;
      - add rows for "fcm false in /health", "Push needs the installed app, not Expo Go", "Notifications are off", "banner never arrives on Android (check the `google-services.json` package name, Firebase project, battery optimisation)" and "iPhone: BadDeviceToken in server log (bundle ID or environment mismatch)";
      - include the `expo-doctor` warning text from Task 6, if there was one.

- [ ] **Step 4: Update `mobile/AGENTS.md`.** Replace "It must keep running in Expo Go, so use only libraries that Expo Go includes" with: the app runs as a development build (`eas build --profile development`); Expo Go still opens it for screen work, but without push; adding native libraries is allowed and needs a new development build.

- [ ] **Step 5: Check the docs against the code.**
  - Grep for leftovers: `grep -rn "WebSocket\|/ws\|No Firebase\|Expo Go\|online" README.md RUN_APP.md mobile/AGENTS.md`. Each remaining hit must be intentional, such as the Expo Go limitation note.
  - Run the whole server suite once more: `cd server && .venv/Scripts/python -m pytest -q`. Expected: all pass.
