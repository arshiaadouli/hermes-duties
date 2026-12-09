# MessageListener

React Native (Expo) app for Android and iOS that shows messages sent from a FastAPI server. Messages are stored in MongoDB and pushed to the phone as notifications: through Firebase Cloud Messaging (FCM) on Android and through Apple Push Notification service (APNs) on iPhone. Banners appear even when the app is closed.

## How it works

```
app launch ─► notification permission ─► push token from the phone
           ─► PUT /devices/{device_id}  (platform, push token)
           ─► GET /messages             (fill the list)

sender (send.py, curl, any backend)
   │  POST /messages
   ▼
FastAPI server ──► MongoDB (messages, devices)      saved first
   ├──► Android tokens ──► FCM  ──► phone
   └──► iPhone tokens  ──► APNs ──► phone

phone: banner (app open, in the background or closed) ─ tap ─► app opens ─► GET /messages
```

- On every start, and whenever it comes back to the foreground, the app registers its random device ID and its push token with the server.
- Every message is saved to MongoDB before it is pushed. A push that fails or is dismissed only loses the banner: the app's list always comes from `GET /messages`.
- The server sends straight to Google and Apple. There is no Expo push service or other relay in between.

## What can still stop a banner

- Notifications are turned off for the app in the phone's settings. The app then says "Notifications are off. Allow them in Settings".
- On Android, the app was **force-stopped** (Settings → Apps → Force stop). Android delivers no pushes to it until it is opened again. Swiping it away from recent apps is fine.
- Some Android phones (Xiaomi, Samsung, Huawei and others) have battery savers that can delay pushes. Setting the app's battery use to "Unrestricted" helps.
- The push service for that platform isn't set up on the server. `/health` shows which ones are.

In each case the message is still saved, and it shows in the list when the app is opened.

## 1. Server (FastAPI + MongoDB)

```bash
cd server
python -m venv .venv
.venv\Scripts\activate            # Windows. macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Settings go in `server/.env` (see `server/.env.example`):

| Variable     | Purpose |
|--------------|---------|
| `DB_URI`     | MongoDB connection string |
| `DB_NAME`    | Database name |
| `API_KEY`    | Optional. If set, sending (`POST /messages`) and `GET /devices` need the header `X-API-Key: <value>` |
| `HOST`       | Where the server listens. Default `0.0.0.0`: every network the computer is on, so phones on the same LAN can reach it. `127.0.0.1` means this computer only |
| `PORT`       | Default `8002`. If you change it, change `SERVER_PORT` in `mobile/src/config.js` to match |
| `SERVER_URL` | Used by `send.py` only: where the server runs (default `http://localhost:8002`) |
| `FIREBASE_CREDENTIALS` | Path to the Firebase service-account key (JSON). Needed for Android pushes |
| `APNS_KEY_FILE` | Path to the Apple push key (`.p8`). Needed for iPhone pushes |
| `APNS_KEY_ID` | That key's 10-character Key ID |
| `APNS_TEAM_ID` | Your Apple Developer Team ID |
| `APNS_BUNDLE_ID` | The app's bundle identifier: `com.fuelzone.messagelistener` |
| `PUBLIC_BASE_URL` | How the phone reaches the server, e.g. `http://100.x.y.z:8002`. Needed for pictures ([Pictures](#pictures-in-notifications)) |
| `MEDIA_SECRET` | Signs the picture links. Falls back to `API_KEY` |
| `ANPR_ENTRY_ROOT`, `MEDIA_DIR`, `MEDIA_RETENTION_DAYS`, `ANPR_WAIT_SECONDS` | Where the ANPR event folders are (default `/mnt/anpr/entry`), where the resized copies go (`media`), how long they are kept (30 days), how long to wait for a new event's files (5 s) |

- Relative paths are read from the `server/` folder. Keep the key files in `server/secrets/`, which is excluded from version control, and never put them in `mobile/`.
- Each push service is optional. If one is missing or its key doesn't load, the server logs it once at startup, starts anyway, and skips that platform. [RUN_APP.md](RUN_APP.md) walks through getting both keys.

Run it:

```bash
python -m app
```

To restart it on Windows, run `.\run.ps1` from `server/` (or `run.cmd` from cmd or Explorer). It stops whatever is listening on port 8002, waits for the port to be free, then starts `python -m app` with the `.venv` in that terminal. You don't need to activate the virtual environment first.

- It listens on your local network and prints the address to use from other devices, such as `Server: http://192.168.1.10:8002`.
- On startup it checks the database connection and creates the indexes for the `messages` and `devices` collections.
- Interactive API docs: http://localhost:8002/docs

### API

| Method | Path | What it does |
|--------|------|--------------|
| `POST` | `/messages` | Body `{"title": "...", "body": "...", "device_id": "...", "image_path": "...", "actionable": false}`. Saves the message and pushes it. Leave out `device_id` to send to every device. `image_path` is optional, see [Pictures](#pictures-in-notifications). `actionable: true` adds Accept and Decline buttons, see [Accept / Decline notifications](#accept--decline-notifications). Returns the message plus `delivered`: how many devices FCM or APNs accepted the push for. |
| `GET`  | `/messages?device_id=…&limit=…` | Message history, newest first: messages to everyone plus messages to that device. `limit` 1–200, default 50. Without `device_id`, only messages to everyone. A message with pictures has an `images` object of links. |
| `GET`  | `/media/{message_id}/{banner\|detail\|plate}.jpg?sig=…` | One resized picture. The `sig` in the link is the only access check; links never expire and the picture never changes, so it is sent with `Cache-Control: immutable`. |
| `PUT`  | `/devices/{device_id}` | The app's registration. Body `{"platform": "android" \| "ios", "push_token": "...", "apns_environment": "development" \| "production" \| null}`. `push_token: null` clears the stored token; leaving it out keeps it. No API key needed. |
| `GET`  | `/devices` | Registered devices with `platform`, `can_push`, and first/last-seen times. Tokens are never returned. |
| `GET`  | `/health` | Checks the database, and shows which push services are set up: `{"status": "ok", "fcm": true, "apns": false}`. |

A banner shows at most about 1,000 bytes of the body, ending with "…" if it was cut. Pushes are limited to 4 KB, and the full text is always in the app's list.

When FCM or Apple says the app is no longer installed on a phone, the server forgets that phone's token. Other errors are logged and the token is kept.

### Tests

```bash
pip install -r requirements-dev.txt
pytest
```

The tests use a temporary `<DB_NAME>_test` database on the same MongoDB server and drop it when they finish. They never contact Google or Apple.

### Pictures in notifications

Pass the absolute path of an ANPR event picture, or of the event folder, as `image_path`:

```bash
python send.py "Entry" "1RS3CO" --image "/mnt/anpr/entry/2026-12-08/15-16-47@510/1RS3CO.jpg"
```

The server finds the event's other files from that path (`<plate>.jpg`, `<plate>.vehicleBody.jpg`, `<plate>.plate.jpg`), waits up to `ANPR_WAIT_SECONDS` for any that are still being written, and saves resized copies in `MEDIA_DIR`: `banner` (the vehicle crop, at most 800 px), `detail` (the full frame, at most 1600 px) and `plate` (the plate crop). It never writes under `ANPR_ENTRY_ROOT`, and a path outside it is refused with HTTP 422.

- The push carries links, not file paths. Android shows `banner` in the notification itself (FCM allows up to 1 MB, the resized copy is far below that). All links are in the push data and in `images` of `GET /messages`; the app's details screen loads `detail` and `plate` and keeps them in its image cache.
- If the files never turn up or can't be read, the message still goes out as text only and the server logs why.
- The server must be reachable by the phone at `PUBLIC_BASE_URL` when the push arrives. Off the LAN or Tailscale, the banner has no picture and the app falls back to text.
- iPhones get the text banner and the picture inside the app. The push already asks for a picture (`mutable-content`, `image_url`), but showing it in the banner also needs a Notification Service Extension in the iOS build, which isn't set up yet.
- Plate and vehicle photos appear on the lock screen like any banner text. On Android, hide sensitive notification content in the system settings if that matters.
- Copies older than `MEDIA_RETENTION_DAYS` are deleted at startup and once a day. After that the message stays, without its pictures.

### Accept / Decline notifications

`"actionable": true` (or `python send.py "Title" "Text" --actions`) sends a second type of notification: the same title and text, plus **Accept** and **Decline** buttons. Pressing one opens the app and, for now, only logs `accept` or `decline` in the app's console (`handleActionResponse` in `mobile/src/notifications.js` is where the real work goes).

- The buttons are registered by the app under the category id `accept_decline` (`ACTION_CATEGORY` in `server/app/push.py` and `mobile/src/notifications.js`); the push only names the category. A phone that hasn't started the new build yet shows the banner without buttons.
- **Android:** FCM's own banner can't have buttons, so this push is data-only and the app builds the banner (expo-notifications does that when the app is closed or in the background; the app does it itself when it is open). The price: no picture in the banner. The picture is still in the app's list and details screen.
- **iPhone:** the normal alert with the category added; touch and hold the banner to see the buttons.
- The web build shows these as plain browser notifications, without buttons.

## 2. Send a message

```bash
cd server
python send.py "Hello" "This should pop up right away"       # every device
python send.py "Hello" "Just you" <device-id>                # one device (the app shows its ID)
```

Or from anything that can make an HTTP request. Add the `X-API-Key` header only if `API_KEY` is set in `server/.env`, and the `device_id` field only to send to one phone.

curl (Git Bash, macOS, Linux):

```bash
curl -X POST http://localhost:8002/messages \
  -H "Content-Type: application/json" \
  -H "X-API-Key: your-api-key" \
  -d '{"title": "Hello", "body": "From curl", "device_id": "<device-id>"}'
```

PowerShell:

```powershell
$message = @{ title = "Hello"; body = "From PowerShell" } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://localhost:8002/messages `
  -ContentType "application/json; charset=utf-8" `
  -Headers @{ "X-API-Key" = "your-api-key" } `
  -Body ([Text.Encoding]::UTF8.GetBytes($message))
```

Python: [`server/examples/push_message.py`](server/examples/push_message.py) has a `push_message()` function to copy into your own code. It uses only the standard library. Run the file itself to send a test message to every phone, then one to a single phone.

The answer (HTTP 201):

```json
{"id": "6754…", "title": "Hello", "body": "From curl", "device_id": null,
 "created_at": "2026-12-07T06:30:00.123000Z", "delivered": 2}
```

- `delivered` is how many phones FCM or APNs accepted the push for. `0` means no banner went out, but the message is still saved and shows in the app's list.
- HTTP 401 means the API key is missing or wrong.
- HTTP 422 means the input is invalid, and the answer says which field: `title` must be 1–200 characters, `body` at most 4000, and `device_id` 8–64 letters, digits, `-` or `_`.
- `GET /devices` (same API key) lists the phones' IDs, with `can_push` showing which have a push token.

## 3. App

The app is an Expo project in [`mobile/`](mobile/). To receive pushes it has to be **installed on the phone as its own app**. Expo Go can't receive this server's pushes. EAS Build makes the app in Expo's cloud, so you still don't need Android Studio, Xcode or a Mac.

Day to day you install a **development build** once, then load your latest code into it from `npx expo start`, as Expo Go did. Step-by-step setup (Firebase, the Apple key, the builds, the server address, troubleshooting) is in **[RUN_APP.md](RUN_APP.md)**.

The app ID is `com.fuelzone.messagelistener` on both platforms. The Firebase Android app, `mobile/google-services.json` and `APNS_BUNDLE_ID` must all use it.

| File | What it does |
|------|--------------|
| `mobile/App.js` | The screen: notification status, device ID, message list (pull down to refresh) |
| `mobile/src/registration.js` | Keeps the phone registered with the server; retries while it's unreachable |
| `mobile/src/notifications.js` | Permission, Android channel, the Accept / Decline buttons, the phone's push token, banners while the app is open |
| `mobile/src/api.js` | `GET /messages` and `PUT /devices/{id}` |
| `mobile/src/deviceId.js` | Random device ID, kept in AsyncStorage |
| `mobile/src/config.js` | Server address |
| `mobile/app.json` | App name, app ID, Firebase file, push settings, plain `http://` allowed |
| `mobile/eas.json` | Cloud build profiles: `development` (the installable dev app), `preview` (standalone APK / internal iOS build) and `production` (stores) |
| `mobile/google-services.json` | Not included: you download it from Firebase (see RUN_APP.md) |

Expo Go still opens the app if you only want to work on the screen. It shows the message list and "Push needs the installed app, not Expo Go".
