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
| `API_KEY`    | Optional. If set, every API call needs the header `X-API-Key: <value>` except these: `GET /health`, `POST /login`, `POST /login/verify`, `GET /messages`, the pictures (`GET /media/...`), the app's own registration (`PUT /devices/{device_id}`), `GET /notifications`, `GET /notifications/{notification_id}`, `GET /groups/notifications` and `GET /groups/{group_id}/notifications`. The app's Settings screen sends it to save a user's name: put the same value in `mobile/.env.local` as `EXPO_PUBLIC_API_KEY` (anyone who has the app can then read it) |
| `CLERK_SECRET_KEY` | The Secret key from the Clerk dashboard. Needed for the app's login ([Login](#login)) |
| `SMTP_PASSWORD` | The password of the mailbox email is sent from (`SENDER` in `server/app/mail.py`). Needed for the app's login, which emails a code. To try it, call `POST /email_send` with the body `{"receiver": "you@example.com", "subject": "Test"}`: it emails that address a random code that can't be used to log in |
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
- On startup it checks the database connection, creates the indexes for the `messages`, `devices` and `users` collections, and makes the `notification_users` and `roles` collections with their rules when they are not there yet (see below).
- It refuses to start on a database that still has records from before notifications and roles, and says which it found: records in `application_users`, records of `notification_users` that still say `applicationId` (or the unique index that collection had as `application_users`), a group that lists `applicationIds` and no `notificationIds`, a message that still says `applicationId` or `application_id`, or a user whose role is still text and who has no `roleId`. Move such a database with the server stopped: `python move_old_data.py` in `server/`. The script renames `applications` to `notifications`, copies `application_users` into `notification_users`, renames `applicationIds` on groups and `applicationId` / `application_id` on messages, and turns each user's role text into a record of `roles` in the user's first group (a user in no group gets a role in no group: give it one with `PUT /roles/{role_id}`). Running it again changes nothing. Afterwards, add the applications with `POST /applications` and give each notification its `application_id` with `PUT /notifications/{notification_id}`.
- If someone later types a record in under an old name (`applicationIds` on a group, or a role text on a user who has no `roleId`, say), the server refuses to start again and the same script renames just that. The records of `applications` are taken for the old ones, and renamed, when a link, group or message from before names one of them, or when the database has records from before, no notifications and no `roles` collection yet (today's server makes that one at its first start); otherwise they stay in `applications`.
- The script stops and says what to do by hand in three cases. An old name holds the id of a record of `applications` while `notifications` holds records too: nothing is changed. `application_users` and a `notification_users` from before the move both hold records: nothing is changed. A link that `notification_users` would refuse (an id missing, or `operations` that is not a list of the known ones): what is already moved stays, and the rest follows on the next run.
- Interactive API docs: http://localhost:8002/docs

### API

| Method | Path | What it does |
|--------|------|--------------|
| `POST` | `/login` | Step one of the app's login, see [Login](#login). Body `{"email": "..."}`. Emails a 6-digit code to that address and answers `{"status": "sent"}`. 401 when no user has that email, 503 when `CLERK_SECRET_KEY` is not set, 502 when the email can't be sent (the server log says why). No API key needed. |
| `POST` | `/login/verify` | Step two. Body `{"email": "...", "code": "..."}`. Answers `{"ticket": "...", "user": {...}}`: a one-use Clerk sign-in token, and the user's own record (`id`, `username`, `email`, `first_name`, `last_name`, `role_id`, `role`, `group_ids`; `role` is the slug of their role as text, `null` when they have no role, or it no longer exists), and every field of each group they are in under `groups` (an empty list when they are in none). Each group carries its notifications under `notifications`, each in the form `GET /notifications` lists it, and the users in it (`id`, `username`, `first_name`, `last_name`, by username) under `users`. 401 for a wrong, used or expired code, 502 when Clerk refuses or can't be reached (the server log says why). No API key needed. |
| `POST` | `/messages` | Body `{"title": "...", "body": "...", "short_body": "...", "device_id": "...", "notification_id": "...", "image_path": "...", "actionable": false}`. Saves the message and pushes it. Leave out `device_id` to send to every device. `short_body` is optional, at most 1000 characters: the banner and the app's list show it in place of the body; left out, the list shows the body's first 50 characters. `notification_id` is optional: the id of the notification the message is about (422 when there is no such notification); the push then goes only to the phones of users with a `notification_users` record for that notification, whatever its `operations` (the user signed in on a phone is the `user_id` it registered with), also when `device_id` names one. Its old name, `application_id`, is still accepted and means the same, as are `notificationId` and `applicationId`; `notification_id` counts when more than one is sent. `image_path` is optional, see [Pictures](#pictures-in-notifications). `actionable: true` adds buttons, by the type of notification the message is about, see [Accept / Decline notifications](#accept--decline-notifications). Returns the message plus `delivered`: how many devices FCM or APNs accepted the push for. |
| `GET`  | `/messages?device_id=…&user_id=…&before=…&limit=…` | Message history, newest first: messages to everyone plus messages to that device. `limit` 1–200, default 50. Without `device_id`, only messages to everyone. With `user_id` (who is signed in), of those only the messages about a notification the user has a `notification_users` record for, and the ones about no notification; without it, every message. `before` is a message's id: only messages older than that one are answered, which is how the app asks for the next page (404 when there is no such message). Every message has `notification_id`: `null` when it was sent without one. A message with pictures has an `images` object of links. |
| `POST` | `/messages/keyword` | Searches the stored messages. Body `{"value": "...", "before": "...", "limit": 50, "user_id": "..."}`; only `value` (1–200 characters) is required. It is looked for as plain text, ignoring case, in the title and the body of every message, whichever device it was sent to; with `user_id`, only in the messages about a notification that user has a `notification_users` record for and the ones about no notification. Answers the matches newest first, in the form `GET /messages` lists them; `before` and `limit` page as there (404 when `before` names no message). Needs the API key. |
| `GET`  | `/messages/{message_id}` | One message, whoever it was sent to, in the form `GET /messages` lists them. 404 when there is no such message. Needs the API key, unlike `GET /messages`. |
| `PUT`  | `/messages/{message_id}` | Changes a stored message. Body `{"title": "...", "body": "...", "short_body": "...", "notification_id": "..."}`; a field left out keeps its value. `title` is 1–200 characters, `body` at most 4000 (it may be empty) and `short_body`, the preview the app's list shows, at most 1000; any of the three sent as `null` keeps its value. `notification_id` is the id of an existing notification (422 when there is none), or `null`: the message is then about none. A new `body` sent without `short_body` remakes a preview that was cut from the old body (its first 50 characters); a preview the sender wrote stays. 422 when none of the four is sent, and for any other field, such as `device_id`, `image_path` or the old name `application_id`. Nothing is pushed again. Answers the changed message in the form `GET /messages` lists them. 404 when there is no such message. Needs the API key. |
| `DELETE` | `/messages/{message_id}` | Removes a stored message and the resized copies of its pictures in `MEDIA_DIR`, so its picture links answer 404 from then on. A banner a phone already shows stays, and a phone whose list ended at that message gets 404 for its next page until it reloads the list. Answers 204 with no body; 404 when there is no such message. Needs the API key. |
| `GET`  | `/media/{message_id}/{banner\|detail\|plate}.jpg?sig=…` | One resized picture. The `sig` in the link is the only access check; links never expire and the picture never changes, so it is sent with `Cache-Control: immutable`. |
| `PUT`  | `/devices/{device_id}` | The app's registration. Body `{"platform": "android" \| "ios", "push_token": "...", "apns_environment": "development" \| "production" \| null, "user_id": "..."}`. `push_token: null` clears the stored token; leaving it out keeps it. `user_id` is the user signed in on the phone, whose `notification_users` records decide which pushes about a notification it gets: `null` when nobody is, and leaving it out keeps whoever is stored. No API key needed. |
| `POST` | `/devices` | Adds a new device in a group. Body `{"id": "...", "platform": "android" \| "ios", "group_id": "...", "push_token": "...", "apns_environment": ...}`; `id`, `platform` and `group_id` are required. Answers 201 with the device and its `group`, 409 when the id is already registered (nothing is changed), 422 when there is no such group. |
| `PUT`  | `/devices/{device_id}/group` | Moves an existing device to another group. Body `{"group_id": "..."}`. Answers with the device and its new `group`; 404 when there is no such device, 422 when there is no such group. Nothing else about the device changes. |
| `GET`  | `/devices` | Registered devices with `platform`, `can_push`, first/last-seen times, and `group`: the whole record from the `groups` collection that the device's `groupId` points to (its `_id` as `id`), or `null`. Tokens are never returned. |
| `GET`  | `/groups` | Every group with all its fields, by name. `notificationIds` is the list of notifications the group connects to. |
| `GET`  | `/groups/{group_id}` | One group, with all its fields. 404 when there is no such group. Needs the API key. |
| `POST` | `/groups` | Adds a group. Body `{"name": "...", "slug": "...", "notification_ids": ["..."]}`; `name` and `slug` are required, and `slug` is letters, digits, `-` and `_`. `notification_ids` (or `notificationIds`, the name the answer carries) lists the notifications the group connects to: each must be an existing notification's `id` (422 otherwise). Answers 201 with the group and its `id`. |
| `PUT`  | `/groups/{group_id}` | Changes a group. Body `{"name": "...", "slug": "...", "notification_ids": ["..."]}`; a field left out keeps its value. `notification_ids` replaces the whole list of the notifications the group connects to (422 when one of them doesn't exist); `[]` connects it to none. 404 when there is no such group. |
| `DELETE` | `/groups/{group_id}` | Removes a group. Answers 204 with no body; 409 while devices, users or roles are still in it (move the devices with `PUT /devices/{device_id}/group`, take the users out with `PUT /users/{user_id}`, and delete its roles or move them with `PUT /roles/{role_id}` first); 404 when there is no such group. |
| `GET`  | `/applications` | Every application with all its fields (`id`, `name`, `slug`), by name. An application can have many notifications and a notification belongs to one application: each record in the `notifications` collection names its application, as `applicationId`. |
| `GET`  | `/applications/{application_id}` | One application, with the same fields. 404 when there is no such application. Needs the API key. |
| `POST` | `/applications` | Adds an application. Body `{"name": "...", "slug": "..."}`, both required; the slug takes letters, digits, `-` and `_` only. Answers 201 with the application and its `id`. Notifications are put in it with `POST /notifications`. |
| `PUT`  | `/applications/{application_id}` | Changes an application's `name` or `slug`; a field left out keeps its value. Answers it in the form `GET /applications` lists it. 404 when there is no such application. |
| `DELETE` | `/applications/{application_id}` | Removes an application. Answers 204 with no body; 409 while a notification still belongs to it (delete its notifications or move them with `PUT /notifications/{notification_id}` first); 404 when there is no such application. |
| `GET`  | `/notifications` | Every notification with all its fields (`id`, `name`, `slug`), with `application_id`, the application it belongs to (`null` on a record that names none), and `group_ids`, the groups it is in, by name. A notification can be in many groups and a group can have many notifications: each record in the `groups` collection lists the notifications it connects to, as `notificationIds`. No API key. |
| `GET`  | `/notifications/{notification_id}` | One notification, in the same form. 404 when there is no such notification. No API key. |
| `GET`  | `/groups/{group_id}/notifications` | The notifications in that group, in the same form. An empty list when there is no such group. No API key. |
| `GET`  | `/groups/notifications?group_ids=...&group_ids=...` | The notifications in any of those groups, each once, in the same form. 422 when no `group_ids` is given. No API key. |
| `POST` | `/notifications` | Adds a notification to an application. Body `{"name": "...", "slug": "...", "application_id": "..."}`, all required; the slug takes letters, digits, `-` and `_` only, and `application_id` is the id of an existing application (422 when there is none). Answers 201 with it, in the form `GET /notifications` lists it, with `group_ids` empty: it is in no group until a group's `notificationIds` lists it (`PUT /groups/{group_id}` with `notification_ids`). |
| `PUT`  | `/notifications/{notification_id}` | Changes a notification's `name` or `slug`, or moves it to another application with `application_id` (422 when there is no such application); a field left out keeps its value. Answers it in the same form. 404 when there is no such notification. |
| `DELETE` | `/notifications/{notification_id}` | Removes a notification, takes it out of every group's `notificationIds` and removes its `notification_users` records. Messages about it stay, and keep its id as their `notification_id`. Answers 204 with no body; 404 when there is no such notification. |
| `GET`  | `/roles` | Every role, by group then slug: `id`, `slug`, `group_id`. A role belongs to one group, and a group can have many roles. |
| `GET`  | `/roles/{role_id}` | One role, with the same fields. 404 when there is no such role. Needs the API key. |
| `POST` | `/roles` | Adds a role to a group. Body `{"slug": "...", "group_id": "..."}`, both required; the slug takes letters, digits, `-` and `_` only, at most 64 of them, and may be empty (`""`); `group_id` is the id of an existing group (422 when there is none). Answers 201 with the role. A user is given it with `POST /users` or `PUT /users/{user_id}`. |
| `PUT`  | `/roles/{role_id}` | Changes a role's `slug`, or moves it to another group with `group_id` (422 when there is no such group); a field left out keeps its value, and an empty `slug` is a value: it is stored. The users who have the role keep it. 422 when neither is sent; 404 when there is no such role. |
| `DELETE` | `/roles/{role_id}` | Removes a role. Answers 204 with no body; 409 while a user still has it (give them another role, or none, with `PUT /users/{user_id}` first); 404 when there is no such role. |
| `GET`  | `/users` | Everyone who can log in, by username: `id`, `username`, `email`, `first_name`, `last_name`, `role_id`, `role`, `group_ids`. `role_id` is the id of the user's role and `role` that role's slug as text; both are `null` when they have none, and `role` also when the role no longer exists. Never passwords. |
| `GET`  | `/users/{user_id}` | One user, with the same fields. 404 when there is no such user. |
| `GET`  | `/users/{user_id}/detail` | One user as `POST /login/verify` answers them under `user`: their record with `groups`, and each group's `notifications` and `users`. The app asks for it after each save in Settings, to show what the server has now. 404 when there is no such user. |
| `POST` | `/users` | Adds someone who can log in. Body `{"username": "...", "email": "...", "first_name": "...", "last_name": "...", "role_id": "...", "group_ids": ["..."]}`; only `username` (no spaces) is required, but the login code is sent to `email`, so a user without one can't log in until `PUT /users/{user_id}` gives them one. `role_id`, if given, is the id of an existing role (422 when it is not an id, or there is no such role). Each of `group_ids` must be an existing group's `id` (422 otherwise). A user can be in many groups, and a group can have many users. A user has no password. Answers 201 with the user, in the form `GET /users` lists them; 409 when the username or the email is another user's. |
| `PUT`  | `/users/{user_id}` | Changes a user. Body `{"username": "...", "email": "...", "first_name": "...", "last_name": "...", "role_id": "...", "group_ids": ["..."]}`; a field left out keeps its value. `role_id` is the id of an existing role (422 when it is not an id, or there is no such role); the app shows its add, edit and delete buttons to an owner only, a user whose role has the slug `owner`. `"role_id": null` takes the user's role away; any other field sent as `null` keeps its value. The `role` text this call took before is refused with 422, as is any field the body doesn't have. `group_ids` replaces the whole list of the user's groups (422 when one of them doesn't exist); `[]` takes the user out of every group. 409 when the username or the email is another user's. A new username is given to the user's Clerk account too; if Clerk can't be reached the answer is 502 and the username stays as it was. The login code goes to the new `email` from then on. 404 when there is no such user. |
| `GET`  | `/groups/{group_id}/users` | The users in that group, in the form `GET /users` lists them, by username. An empty list when there is no such group. |
| `GET`  | `/groups/users?group_ids=...&group_ids=...` | The users in any of those groups, each once, in the same form. 422 when no `group_ids` is given. |
| `DELETE` | `/users/{user_id}` | Removes a user, so they can no longer log in, along with their `notification_users` records. Their Clerk account is removed first, which frees the username; if Clerk can't be reached the answer is 502 and nothing is deleted. Answers 204 with no body; 404 when there is no such user. |
| `GET`  | `/notification_users` | What every user may do in every notification: `id`, `notification_id`, `user_id`, `operations`, by notification then user. At most 500 records. |
| `GET`  | `/notification_users/{notification_user_id}` | One record, with the same fields. 404 when there is none with that id. |
| `POST` | `/notification_users` | Puts a user in a notification: their phones get its pushes and their list its messages, whatever the `operations`. Body `{"notification_id": "...", "user_id": "...", "operations": ["read", "write"]}`; `notification_id` and `user_id` are required. `operations` lists `read`, `write`, both or neither; left out, it is neither. Answers 201 with the record; 422 when the notification or the user doesn't exist, 409 when the pair already has a record. |
| `PUT`  | `/notification_users/{notification_user_id}` | Body `{"operations": [...]}`: replaces the record's whole list. The notification and the user can't be changed: delete the record and add another. 404 when there is none with that id. |
| `DELETE` | `/notification_users/{notification_user_id}` | Removes a record, so the user may do nothing in the notification and no longer gets its pushes or messages. Answers 204 with no body; 404 when there is none with that id. |
| `GET`  | `/health` | Checks the database, and shows which push services are set up: `{"status": "ok", "fcm": true, "apns": false}`. |

An id in a path is 24 hex characters in lower case; anything else answers 422, not 404. Every list answers at most 500 records. A `PUT` with nothing to change (`{}`, or only `null`s) answers 422.

The `notification_users` collection says what a user may do in a notification: one record per pair, `{"notificationId": "...", "userId": "...", "operations": ["read", "write"]}`. Both ids are the 24-character ids as text, and `operations` lists `read`, `write`, both or neither, and may be left out: the user may then do nothing. MongoDB itself refuses a record that breaks these rules or repeats a pair, so one put in by hand follows them too. The server gives the collection these rules when it makes it: one that is already there keeps the rules it has. The `/notification_users` routes above read and write it, under the names `notification_id` and `user_id`. Having a record, whatever its `operations`, is what gets a user the notification's pushes and its messages in the list and the search; the user's groups don't count for that. No route checks the `operations` yet: the server lets a caller with the API key do anything, whatever their records say.

The `roles` collection holds the roles a user can have: one record per role, `{"slug": "...", "groupId": "..."}`. `groupId` is the id, as text, of the one group the role belongs to; a group can have many roles, and many users can have the same role (a user's `roleId` is the id of their one role). The collection's own rules insist only on `slug`: MongoDB itself refuses a role that has no `slug`, or whose `slug` or `groupId` is not text, so one put in by hand follows these rules too; the slug may be empty. `groupId` may be left out there, though `POST /roles` asks for both; a role without a group is answered with `group_id` `null`. The server gives the collection these rules when it makes it: a `roles` collection that is already there keeps the rules it has. The `/roles` routes above read and write it, under the names `slug` and `group_id`, and only they keep the slug to letters, digits, `-` and `_` and check that the group exists. No route checks a user's role, nor that it is a role of one of the user's groups: the app decides what it shows by the role's slug.

A banner shows at most about 1,000 bytes of the body, ending with "…" if it was cut. Pushes are limited to 4 KB, and the full text is always in the app's list.

When FCM or Apple says the app is no longer installed on a phone, the server forgets that phone's token. Other errors are logged and the token is kept.

### Login

The app opens on a login screen. Who gets in is decided by the `users` collection: one record per user, with the `email` a login code is sent to and a `username` (`username`, `firstName` and `lastName` are passed on to Clerk).

1. The app sends the email address to `POST /login`.
2. If a user has that address, the server emails them a 6-digit code and keeps it in the `login_codes` collection. A code works once, for 10 minutes and for 5 guesses; asking again replaces it.
3. The app sends the address and the code the user typed to `POST /login/verify`.
4. If the code is right, the server asks [Clerk](https://clerk.com) for a one-use sign-in token for that user. On a user's first login it first makes their Clerk user, with the record's `_id` as `external_id`.
5. The app trades the token for a Clerk session, kept in the phone's secure storage, so the user stays signed in until they tap **Sign out**.
6. The same answer carries the user's record and their groups (the groups their `groupIds` list points to; a user can be in many groups and a group can have many users, while a device is in one). The record has their role as text under `role`: the slug of the role their `roleId` points to, or `null` when they have no role or it no longer exists. Each group comes with its notifications and its users. The app keeps both in its Redux store and on the phone, and the Settings screen shows them. They are as fresh as the last sign-in or the last time Settings asked for them again, which it does after each save (`GET /users/{user_id}/detail`): a change made elsewhere shows after either.

Setup, once:

1. Make an application in the [Clerk dashboard](https://dashboard.clerk.com). Under **User & authentication**, turn **Username** and **Password** on, make sure email address and phone number are not required, and set the sign-up mode to **Restricted**, so the only Clerk users are the ones this server makes.
2. From **API keys**, put the Secret key in `server/.env` as `CLERK_SECRET_KEY`. Put the Publishable key in `mobile/.env.local` as `EXPO_PUBLIC_CLERK_PUBLISHABLE_KEY` (`npx clerk env pull`, run in `mobile/`, writes it there). That file is not sent to EAS Build, so before building a standalone app put the key in `mobile/src/config.js` (`CLERK_PUBLISHABLE_KEY`) instead.
3. Make a new development build of the app (it gained native code for the secure storage).

The phone now needs the internet as well as the server: Clerk is a hosted service, and the app asks it for the session every time it starts.

The login decides what the app shows. The other paths of this server are as open as before.

### Tests

```bash
pip install -r requirements-dev.txt
pytest
```

The tests use temporary databases on the same MongoDB server, `<DB_NAME>_test` and `<DB_NAME>_test_move`, and drop them when they finish. They never contact Google, Apple or Clerk.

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

`"actionable": true` (or `python send.py "Title" "Text" --actions`) sends a second type of notification: the same title and text, plus buttons, **Accept** and **Decline** unless the type of notification the message is about has its own. Pressing one opens the app and runs that button's `onPress` from `ACTION_CATEGORIES` in `mobile/src/notifications.js`. For now each one only logs the press and the message id in the app's console; put the real work there.

- The buttons go by the type of notification the message is about: the record of the `notifications` collection that its `notification_id` names (the field's old name, `application_id`, is still accepted). The type is that notification's slug with `-` written `_`, so `anpr-gated` is `anpr_gated`; a message about no notification has the type `accept_decline`. The push only names the type, as the banner's category (`action_category` in `server/app/push.py`); `ACTION_CATEGORIES` in `mobile/src/notifications.js` lists the buttons of each type, with each button's text and what a press does, and the app registers them on the phone when it starts.
- A notification type that `ACTION_CATEGORIES` doesn't list gets the banner without buttons, and so does a phone that hasn't started the new build yet. Add a line there for every new notification that sends `actionable` messages.
- **Android:** FCM's own banner can't have buttons, so this push is data-only and the app builds the banner (expo-notifications does that when the app is closed or in the background; the app does it itself when it is open). The price: no picture in the banner. The picture is still in the app's list and details screen.
- **iPhone:** the normal alert with the category added; touch and hold the banner to see the buttons.
- The web build shows these as plain browser notifications, without buttons.

## 2. Send a message

```bash
cd server
python send.py "Hello" "This should pop up right away"       # every device
python send.py "Hello" "Just you" <device-id>                # one device (the app shows its ID)
python send.py "Car at the gate" "1RS3CO" --notification <notification-id>   # says which notification it is about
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

Python: [`server/examples/push_message.py`](server/examples/push_message.py) has a `push_message()` function to copy into your own code (its `notification_id` argument says which notification the message is about). It uses only the standard library. Run the file itself to send a test message to every phone, then one to a single phone.

The answer (HTTP 201):

```json
{"id": "6754…", "title": "Hello", "body": "From curl", "short_body": "From curl", "device_id": null,
 "notification_id": null, "created_at": "2026-12-07T06:30:00.123000Z", "images": null, "delivered": 2}
```

- `delivered` is how many phones FCM or APNs accepted the push for. `0` means no banner went out, but the message is still saved and shows in the app's list.
- HTTP 401 means the API key is missing or wrong.
- HTTP 422 means the input is invalid, and the answer says which field: `title` must be 1–200 characters, `body` at most 4000, `device_id` 8–64 letters, digits, `-` or `_`, and `notification_id`, if given, the id of an existing notification.
- `GET /devices` (same API key) lists the phones' IDs, with `can_push` showing which have a push token and `group` showing each phone's group.

## 3. App

The app is an Expo project in [`mobile/`](mobile/). To receive pushes it has to be **installed on the phone as its own app**. Expo Go can't receive this server's pushes. EAS Build makes the app in Expo's cloud, so you still don't need Android Studio, Xcode or a Mac.

Day to day you install a **development build** once, then load your latest code into it from `npx expo start`, as Expo Go did. Step-by-step setup (Firebase, the Apple key, the builds, the server address, troubleshooting) is in **[RUN_APP.md](RUN_APP.md)**.

The app ID is `com.fuelzone.messagelistener` on both platforms. The Firebase Android app, `mobile/google-services.json` and `APNS_BUNDLE_ID` must all use it.

| File | What it does |
|------|--------------|
| `mobile/App.js` | The screen: notification status, device ID, message list (pull down to refresh) |
| `mobile/src/registration.js` | Keeps the phone registered with the server; retries while it's unreachable |
| `mobile/src/notifications.js` | Permission, Android channel, the Accept / Decline buttons, the phone's push token, banners while the app is open |
| `mobile/src/screens/LoginScreen.js` | The login screen: asks for the email address ([Login](#login)) |
| `mobile/src/screens/OtpScreen.js` | Where the emailed code is typed in |
| `mobile/src/components/ui/` | The shadcn components (React Native Reusables, ported to plain JavaScript): `Text`, `Button`, `Input`, `Label`, `Card`, `Dialog` (the modal). Their colours come from `mobile/global.css` |
| `mobile/src/store.js` | The Redux store: who is signed in (the user's record and groups), also saved in AsyncStorage so a restart keeps it |
| `mobile/src/screens/SettingsScreen.js` | The Settings screen: takes the account from the store, shows the error and notice banners, and lists the sections. Every dialog's Save or Delete goes through its `save` |
| `mobile/src/screens/settings/` | One file per section of the Settings screen (the user's details, their groups, each group's users, the applications, who may do what in them). A section draws its own list and owns its own dialogs; `shared.js` holds what they share. To add a section, add a file here and list it in `SettingsScreen.js` |
| `mobile/src/components/dialogs.js` | The dialogs (modals) a screen opens: `FormDialog` (boxes to type in, lists to pick from), `ConfirmDialog` (a question before a delete) and `useDialog`, which keeps one open at a time |
| `mobile/src/api.js` | One function for every server call. Home uses `GET /messages`, the registration `PUT /devices/{id}`, the login screens `POST /login` and `POST /login/verify`, and the Settings sections the `/users`, `/groups`, `/roles`, `/applications`, `/notifications` and `/notification_users` calls |
| `mobile/src/deviceId.js` | Random device ID, kept in AsyncStorage |
| `mobile/src/config.js` | Server address, Clerk Publishable key |
| `mobile/app.json` | App name, app ID, Firebase file, push settings, plain `http://` allowed |
| `mobile/eas.json` | Cloud build profiles: `development` (the installable dev app), `preview` (standalone APK / internal iOS build) and `production` (stores) |
| `mobile/google-services.json` | Not included: you download it from Firebase (see RUN_APP.md) |

Expo Go still opens the app if you only want to work on the screen. It shows the message list and "Push needs the installed app, not Expo Go".
