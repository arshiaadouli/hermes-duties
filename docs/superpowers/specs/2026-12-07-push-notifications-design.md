# Push notifications through FCM and APNs: design

Date: 2026-12-07
Status: draft, waiting for approval

## Why

Today a phone only gets messages while the app is open. The server pushes each message over a WebSocket, and Android and iOS stop the app, and its socket, once it leaves the screen. The user wants a notification banner on the phone when a message is sent, **even when the app is closed**.

## Goals

- A message sent with `POST /messages` shows as a system notification on Android and iPhone whether the app is open, in the background, or closed (swiped away).
- Tapping the notification opens the app, and the message is in the list.
- Sending doesn't change: the `POST /messages` body and `send.py` usage stay the same. `device_id` targets one phone, and leaving it out targets every phone.
- Every message is still saved in MongoDB first, and the app's list still comes from `GET /messages`. A push that fails or is dismissed loses only the banner, never the message.
- Android can be set up and tested before the Apple side. The user has an Apple Developer membership and will add the Apple key later.

## Non-goals

- **No live connection.** The WebSocket (`/ws`), the in-memory connection hub, the `online` flag and the "Listening for messages" dot are removed. This was the user's decision.
- No Firebase on iPhone. The server sends to iPhones directly through Apple's push service (APNs).
- No Expo push service or other relay.
- No delivery receipts, read state, app-icon badges, images, or scheduled sends.
- No user accounts. The random device ID stays the only identity.

## Anti-goals (failures even if it technically works)

- **Losing a message because a push failed.** Save first, push after. `POST /messages` never fails because a push service is down, rejects a send, or isn't configured.
- **Wiping good tokens because of a configuration mistake**, such as the wrong APNs environment or a wrong Firebase project. Remove a token only when the push service says that token is dead.
- **Push credentials in the app.** The Firebase service-account key and the Apple `.p8` key stay on the server.
- **Two banners for one message.**
- **The server refusing to start** because Firebase or APNs isn't configured yet.

## Constraints

- **App:** Expo SDK 58, React Native 0.88, plain JavaScript, no Expo Router. Native config comes from Continuous Native Generation: there are no `ios/` or `android/` folders, and all native settings go in `app.json` and config plugins. Install packages with `npx expo install`. Read the SDK 58 docs before writing Expo code, as [mobile/AGENTS.md](../../../mobile/AGENTS.md) requires.
- **No Expo Go for push.** Expo Go has had no remote push since SDK 53, and the token has to belong to this app. Day to day, the app runs as a **development build** made in the cloud with EAS Build, so Android Studio and Xcode are still not needed. Standalone installs use the existing `preview` profile. If the app is still opened in Expo Go, it shows the history and explains that push needs the installed build. It must not crash.
- **Server:** Python FastAPI, async pymongo (`AsyncMongoClient`), and pydantic-settings reading `server/.env`. Tests use pytest against a throwaway `<DB_NAME>_test` database.
- With the WebSocket gone, the server holds no in-memory state, so the "one worker process" rule in the README no longer applies.
- The project is not a git repository, so there is nothing to commit.

## Approaches considered

- **A. React Native Firebase on both platforms, with every push sent through FCM.** It needs only one server credential. However, Firebase's messaging library and `expo-notifications` both handle incoming pushes, and developers report Android notifications breaking with both installed. It also needs more native build config, including dynamic frameworks on iOS and Xcode 26.2 or later.
- **B. Keep `expo-notifications` alone. Chosen.** `getDevicePushTokenAsync()` returns an FCM token on Android and an APNs token on iPhone. The server sends Android pushes through FCM HTTP v1 and iPhone pushes through APNs over HTTP/2 with `.p8` token auth. The app gains no messaging library, so there is no clash. This matches Expo's guide "Send notifications with FCM and APNs". The costs are two server credentials and two sending paths. iPhone pushes skip FCM, which would only relay them to APNs anyway.
- **C. Expo's push service.** Dropped. The user asked for FCM, and this option adds a third-party relay.

The user picked **B** and asked to **remove the WebSocket**.

## Design

### Flow

```
app launch ─► Android channel + permission ─► getDevicePushTokenAsync()
           ─► PUT /devices/{device_id}  {platform, push_token, apns_environment}
           ─► GET /messages             (fill the list)

sender ─► POST /messages ─► MongoDB (saved first)
                         ├► Android tokens ─► FCM HTTP v1 ─► phone
                         └► iPhone tokens  ─► APNs        ─► phone

phone: banner in any app state ─ tap ─► app opens ─► GET /messages
```

### Server

**Register a phone: `PUT /devices/{device_id}`.** The body is `{"platform": "android" | "ios", "push_token": string | null, "apns_environment": "development" | "production" | null}`.
- Upsert the device record: `platform`, `push_token`, `apns_environment`, `first_seen` (set on insert only) and `last_seen` (now).
- What `push_token` means (my call):
  - **a string:** store it;
  - **null:** the phone definitely has no token (permission denied, Expo Go, or a simulator), so clear the stored one;
  - **left out:** the app couldn't get its token this time (a passing error), so keep whatever is stored and only update `last_seen`.

  A device with no token is still recorded, so it shows up in `GET /devices`.
- **One token, one device.** If another device record holds the same token, remove it from that record. Otherwise a broadcast reaches the phone twice.
- No API key, like `GET /messages`, because the app has no key. Validation: `device_id` uses the existing pattern, `platform` must be `android` or `ios`, and `push_token` has a sensible maximum length.
- The response is the stored device, without the token.

**`devices` collection:** `_id` = device ID, plus `platform`, `push_token` (absent or null when there is none), `apns_environment`, `first_seen` and `last_seen`. Index `push_token` for the one-token check and for broadcasts. Make it a partial index that covers only string tokens, because many devices may have none (my call).

**`GET /devices`** keeps the API key. `online` is dropped and `can_push: bool` is added. Tokens are never returned.

**`POST /messages`** keeps the same request.
- Save the message, then find the targets. With `device_id`, the target is that device if it has a token. Without it, every device with a token.
- Send to all targets concurrently and return the existing `SentMessage`. `delivered` now counts the devices whose push FCM or APNs **accepted**; it used to count open connections. Update the field description.
- Push errors never change the 201 response.
- Sending happens inside the request, which is fine for tens to hundreds of devices.
- Each push-service call has a timeout of about 10 s, so `POST /messages` answers well within `send.py`'s 15 s timeout (my call).

**Push content:** title and body, plus the message ID as data so the app can tell which message arrived. FCM and APNs both cap a push at 4 KB, and a 4000-character body can be larger than that. Shorten the banner's body to fit, about 1,000 bytes of UTF-8, ending with "…". The full text is still in the app's list (my call).
- **Android (FCM v1):** a *notification* message (`notification.title` and `notification.body`) with `android.priority = "high"`, `android.notification.channel_id = "messages"` (the channel the app creates), the message ID as `android.notification.tag` so a repeat replaces instead of stacking, and `data = {"message_id": <id>}`.
- **iPhone (APNs):** `aps.alert = {title, body}`, `aps.sound = "default"` and a custom key `message_id`. Headers: `apns-topic` = bundle ID, `apns-push-type: alert`, `apns-priority: 10`, `apns-collapse-id` = message ID.
- **Builder: verify** against the SDK 58 `expo-notifications` docs that a notification-type FCM message is displayed when the app is closed and reaches the app's received listener and foreground handler when it is open. If the docs call for a different payload shape, use theirs and note it.

**APNs environment.** Development builds get *sandbox* APNs tokens and `preview`/`production` builds get *production* ones. One iPhone can have either, depending on which build is installed. The app reports its environment with `expo-application`'s `getIosPushNotificationServiceEnvironmentAsync()` (**verify that it exists in SDK 58**). The server stores it per device and sends to the matching APNs host. If the app can't tell, fall back to production.

**Dead tokens:**
- **FCM `UNREGISTERED`:** remove the token.
- **APNs `410 Unregistered`:** remove the token.
- **Everything else**, including FCM `SENDER_ID_MISMATCH` / `INVALID_ARGUMENT` and APNs `400 BadDeviceToken` (usually a wrong environment or bundle ID): log a warning with the device ID and keep the token.
- Remove a token only if the device record still holds that same token, because the phone may have re-registered in the meantime.

**Settings** (`server/.env`, all optional, documented in `.env.example`):

| Variable | Meaning |
|---|---|
| `FIREBASE_CREDENTIALS` | Path to the Firebase service-account JSON. If unset, Android pushes are skipped. |
| `APNS_KEY_FILE` | Path to the Apple push key (`.p8`). |
| `APNS_KEY_ID` | That key's ID. |
| `APNS_TEAM_ID` | Apple Developer team ID. |
| `APNS_BUNDLE_ID` | The app's iOS bundle identifier (the APNs topic): `com.fuelzone.messagelistener`. |

If any `APNS_*` value is missing, iPhone pushes are skipped. A missing service is logged once at startup, and the server still starts. Keep the key files in `server/secrets/` and add `secrets/` to `server/.gitignore`.

**`/health`** also says which push services are configured: `{"status": "ok", "fcm": true, "apns": false}`. This helps during setup.

**`send.py`:** same usage. The output becomes something like `Sent: <id> (pushed to N device(s))`.

**Removed:** `app/hub.py`, the `/ws` route, `Device.online`, the WebSocket tests, and the one-worker note.

**Tests:** the senders sit behind a small interface on `app.state`, so tests can inject a fake that records sends and returns chosen results. The tests never contact Google or Apple. Cover:
- registration upsert;
- moving a token from one device to another;
- targeted sends versus broadcasts;
- the `delivered` count;
- dead-token cleanup only on "unregistered";
- a 201 response even when every push fails or no service is configured;
- the shape of `GET /devices`;
- the `/health` flags.

### App

**Packages:** add `expo-dev-client`, so the development build loads code from `npx expo start`, and `expo-application`, for the APNs environment. Install both with `npx expo install`. No Firebase library.

**`app.json`:**
- `expo-notifications` plugin: `enableRemoteNotifications: true` (adds the APNs entitlement) and `defaultChannel: "messages"`. The Android small-icon choice is the builder's.
- `android.package` and `ios.bundleIdentifier` are both **`com.fuelzone.messagelistener`**. One ID covers every build profile; the user approved one ID and chose this one. It must match the Firebase Android app and `APNS_BUNDLE_ID`. Installing the development build replaces the standalone app on a phone, and the other way round. RUN_APP.md should tell the user to register this ID under Identifiers in their Apple Developer account before setting up Firebase. That reserves it, and if Apple says it's taken, it can be changed before anything depends on it.
- `android.googleServicesFile: "./google-services.json"`. The user downloads this file from Firebase into `mobile/`. It is client config, not a secret, and it must be uploaded with the EAS build.
- No Firebase config file on iOS.

**`eas.json`:** add a `development` profile (`developmentClient: true`, `distribution: "internal"`, Android APK). `preview` and `production` stay.

**`src/notifications.js`:**
- Keep `setNotificationHandler` so pushes show a banner while the app is open.
- `setupNotifications()`: create the Android `messages` channel, ask for permission and, if it is granted, call `getDevicePushTokenAsync()`. It returns the permission state, the token (or null, with the reason) and the APNs environment on iOS. It must not throw in Expo Go or on a simulator.
- Listen for token changes (`addPushTokenListener`) so the app can register again.
- Remove `displayMessage`: banners now come from the push itself, so there are never two.

**`src/api.js`:** remove `openMessageSocket` and add `registerDevice(deviceId, {platform, pushToken, apnsEnvironment})`.

**`App.js`:**
- On launch: set up notifications, get the device ID, register (retry on failure, waiting 1 s, 2 s, 4 s and so on up to 30 s, like the old socket), then load the history. Register again whenever the token changes.
- Reload the history when the app comes back to the foreground, when a push arrives while it's open, when a banner is tapped, and on pull-to-refresh. Pull-to-refresh is my call: with no live connection, it is the manual way to check.
- The status line replaces the connection dot:

  | State | Text |
  |---|---|
  | registered with a token | Notifications on |
  | permission denied | Notifications are off. Allow them in Settings |
  | no token (Expo Go or simulator) | Push needs the installed app, not Expo Go |
  | server unreachable | Can't reach the server, retrying… |
  | no address configured | No server set |

- The device ID line, the server address line and the message list stay as they are.

### Docs

- **[README.md](../../../README.md):**
  - new diagram;
  - rewrite the "limits" section: what remains is pushes not arriving after an Android force-stop or with notifications turned off, and OEM battery savers delaying them;
  - settings table with the new variables;
  - API table: `PUT /devices/{id}`, the new meaning of `delivered`, the `GET /devices` fields, and no `/ws`;
  - drop the one-worker rule.
- **[RUN_APP.md](../../../RUN_APP.md):**
  - replace the Expo Go steps with the development build (install via EAS, then `npx expo start`);
  - Firebase setup: create a project, add the Android app with the package name, download `google-services.json` into `mobile/`, and create a service-account key for `server/secrets/`;
  - a separate "Add iPhone push" section for later: create the APNs key in the Apple Developer portal, note the key ID and team ID, set the bundle ID and the `APNS_*` settings;
  - push troubleshooting.
- **[mobile/AGENTS.md](../../../mobile/AGENTS.md):** replace "must keep running in Expo Go" with: the app runs as a development build, and Expo Go works only for screen work, without push.

### Left to the builder

- **Python libraries:** `firebase-admin` is the expected FCM client. For APNs, use an async HTTP/2 client with JWT token auth, such as `aioapns`, or `httpx` with HTTP/2 plus PyJWT. Don't block the event loop: run synchronous `firebase-admin` calls in a thread or use its async API.
- APNs JWT caching: tokens last up to an hour, so refresh about every 50 minutes.
- Server module layout, such as `app/push.py`.
- Retry details in the app, and the Android notification icon and color.

### Verification

- **Server:** `pytest` passes.
- **App:** `npx expo-doctor` and `npx expo export --platform android --platform ios --output-dir <temp>` both succeed, as `mobile/AGENTS.md` requires.
- **On a phone (the user):**
  - Android development build with `google-services.json` and `FIREBASE_CREDENTIALS`: send with the app open, in the background, and swiped away. A banner should appear each time, and tapping it should show the message in the list.
  - The same on iPhone once the Apple key is set.

## Open

Nothing. The app ID was decided above.
