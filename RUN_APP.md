# Running the app

How to set up push notifications and run the MessageListener app on an Android phone or an iPhone.

The app is an [Expo](https://expo.dev) project (Expo SDK 58, React Native 0.88) in the `mobile/` folder. You don't need Java, Android Studio, Xcode or a Mac:

- **To receive pushes, the app is installed on the phone as its own app.** EAS Build makes it in Expo's cloud. You install a **development build** once (step 5), and it loads your latest code from your computer over Wi-Fi.
- **Expo Go** (the store app) can still open the project for screen work, but it can't receive this server's pushes.

Android works first: steps 1–8. iPhone push needs your Apple Developer membership and is added in step 10, whenever you're ready.

```
MessageListener/
├── server/    ← FastAPI server
└── mobile/    ← the app (Expo project)
```

The app ID is **`com.fuelzone.messagelistener`** everywhere below.

## 1. Install the tools (once)

On your computer:

| Tool | Version | Check with |
|------|---------|------------|
| Node.js | 22.13 or newer (LTS recommended) | `node --version` |

You also need a free [Expo account](https://expo.dev/signup), for EAS Build, and a Google account, for Firebase.

The phone and the computer must be on the **same Wi-Fi network** while you develop. If they can't be, use Tailscale (end of step 7).

## 2. Install the app's packages (once)

```bash
cd mobile
npm install
```

Run `npm install` again whenever `mobile/package.json` changes.

## 3. Set up Firebase (once)

Firebase Cloud Messaging delivers the Android pushes.

**First, reserve the app ID with Apple.** Do this now even though iPhone push comes later: if Apple says the ID is taken, you can still pick another one before anything depends on it.

1. Sign in to [Apple Developer](https://developer.apple.com/account) → **Certificates, Identifiers & Profiles** → **Identifiers** → **+**.
2. Choose **App IDs** → **App**, enter the description `MessageListener`, choose **Explicit**, and enter the Bundle ID `com.fuelzone.messagelistener`.
3. Under **Capabilities**, tick **Push Notifications**. Then **Continue** → **Register**.

If Apple says the identifier is not available, choose another ID, such as `com.fuelzone.messagelistener2`. Then replace `com.fuelzone.messagelistener` with it in `mobile/app.json` (`ios.bundleIdentifier` and `android.package`), in `APNS_BUNDLE_ID`, and in every step below.

**Then Firebase:**

1. Open the [Firebase console](https://console.firebase.google.com) and **create a project**, with any name, e.g. `MessageListener`. Google Analytics is optional; you can turn it off.
2. In the project, **add an app** → **Android**. Package name: `com.fuelzone.messagelistener`. Nickname: anything. Leave the SHA-1 empty. Then **Register app**.
3. **Download `google-services.json`** and save it as `mobile/google-services.json`. Skip Firebase's remaining "add the SDK" steps, because Expo does that for you.
4. Open **Project settings** (the gear) → **Cloud Messaging**. **Firebase Cloud Messaging API (V1)** should say *Enabled*.
5. Still in Project settings → **Service accounts** → **Generate new private key** → **Generate key**. Save the downloaded file as `server/secrets/firebase-service-account.json`, creating the `secrets` folder.
6. In `server/.env`, add:
   ```
   FIREBASE_CREDENTIALS=secrets/firebase-service-account.json
   ```

The service-account key lets anyone send pushes as your project. Keep it only in `server/secrets/`, and never put it in `mobile/` or send it to anyone. `google-services.json` is different: it is app configuration, not a secret, and the build needs it.

## 4. Start the server

In another terminal, from this repo (first-time setup of the Python environment is in [README.md](README.md#1-server-fastapi--mongodb)):

```powershell
cd server
.venv\Scripts\activate                 # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt        # again after this update: it adds the push libraries
python -m app
```

It prints two addresses: `http://localhost:8002` for this computer, and your LAN address, such as `http://192.168.1.10:8002`, for the phone. Open http://localhost:8002/health. It should show `"fcm": true`. If it shows `false`, the server's startup log says why. `"apns": false` is expected until step 10.

**Windows firewall:** the phone connects to two ports on your computer: **8002** for the server, and **8081** for Expo, which serves the app's code. The first time each one starts, Windows asks whether `python.exe` or `node.exe` may accept connections; allow it on **Private** networks. Or allow both ports at once from an administrator PowerShell:

```powershell
New-NetFirewallRule -DisplayName "MessageListener dev" -Direction Inbound -Protocol TCP -LocalPort 8002,8081 -Action Allow -Profile Private
```

Your Wi-Fi or Ethernet connection must be set to *Private* in Windows network settings for that rule to apply. Check with `Get-NetConnectionProfile`, and change it from an administrator PowerShell with `Set-NetConnectionProfile -InterfaceAlias "Wi-Fi" -NetworkCategory Private` (use the name `Get-NetConnectionProfile` shows).

## 5. Build and install the development build (Android)

```bash
cd mobile
npx eas-cli@latest login
npx eas-cli@latest build --platform android --profile development
```

The first time, it asks a few questions. Accept the defaults:
- **Create an EAS project?** Yes. It saves the project ID to `app.json`.
- **Generate a new Android Keystore?** Yes. Expo stores it for you.

The build runs in the cloud and takes several minutes, longer when the free queue is busy. When it finishes, the terminal shows a link and a QR code. Open it on the phone, download the `.apk` and install it. Android asks you to allow installs from your browser the first time.

**When to build again:**
- you change `app.json` or `google-services.json`;
- you add a library with native code;
- you upgrade Expo.

Changes to the JavaScript (`App.js`, `src/`) don't need a new build; they load from your computer (step 6).

## 6. Start the app

```bash
cd mobile
npx expo start
```

A QR code appears in the terminal. Leave this running.

- **Android:** open the installed **MessageListener** app (the development build). It lists the running server; tap it. Or scan the QR code with the phone's camera.
- **iPhone** (after step 10): scan the QR code with the Camera app.

The first load takes a few seconds. Allow notifications when the app asks; on iPhone also tap **Allow** on the *Local Network* prompt.

Changes you save in `mobile/` reload on the phone automatically. Press `r` in the Expo terminal to force a reload.

## 7. The server address

The app shows the address it uses on screen, under the Device ID (`Server: http://…:8002`).

You usually don't need to set it. While the app is loaded from `npx expo start`, it connects to **the computer running Expo, port 8002**. That's right whenever the server runs on that same computer.

Set it yourself in `mobile/src/config.js` (`SERVER_URL_SETTING`) when:

| Situation | Set `SERVER_URL_SETTING` to |
|-----------|-----------------------------|
| The server runs on a different computer | `http://<that computer's Wi-Fi IP>:8002`. Find the IP with `ipconfig` (Windows) or `ipconfig getifaddr en0` (Mac) |
| You started Expo with `npx expo start --tunnel` | The server's Wi-Fi, Tailscale or public address. The automatic address would be the tunnel, which only carries the app's code. |
| You're building a standalone app (step 9) | The address the phone will use day to day, such as `http://192.168.1.10:8002`, a Tailscale address `http://100.x.y.z:8002`, or an `https://` URL. A standalone app has no Expo computer to fall back on, and shows **No server set** without it. |

Never use `localhost`: on the phone it means the phone itself.

**Phone on Tailscale instead of the same Wi-Fi:**
- PowerShell: `$env:REACT_NATIVE_PACKAGER_HOSTNAME="100.x.y.z"; npx expo start`
- macOS/Linux: `REACT_NATIVE_PACKAGER_HOSTNAME=100.x.y.z npx expo start`

Use your computer's Tailscale IP. The app then loads over Tailscale, and it reaches the server at that same address.

**Check from the phone:** open `<server address>/health` in the phone's web browser. You should see `{"status":"ok",...}`. If the browser can't load it, the app can't connect either.

The pushes themselves don't need the phone to reach your server: Google and Apple deliver them. The phone needs the server to register and to load the list.

## 8. Check that it works

1. The screen shows a green dot, **Notifications on**, the **Device ID** and the server address.
2. From this repo's `server` folder, with the virtual environment active:
   ```bash
   python send.py "Hello" "To every device"
   python send.py "Hi" "Only this phone" <device-id-shown-in-the-app>
   ```
   `send.py` should print `pushed to 1 device(s)`.
3. **App open:** a banner appears and the message is in the list.
4. **App in the background** (press Home), then send again: a banner appears.
5. **App closed** (swipe it away from recent apps), then send again: a banner appears. Tap it: the app opens with the message in the list.

## 9. Install the app without your computer (standalone build)

The development build needs `npx expo start` running on your computer. To install a version that works on its own, build the `preview` profile. First set the server address in `mobile/src/config.js` (step 7).

```bash
cd mobile
npx eas-cli@latest build --platform android --profile preview
```

Install it the same way as in step 5. It uses the same app ID, so it replaces the development build on that phone, and the other way round. A standalone app contains the code it was built with: build again to get your changes onto it.

For the stores, build with `--profile production`, then run `npx eas-cli@latest submit`.

## 10. Add iPhone push

This needs your paid Apple Developer membership, plus the app ID you registered in step 3.

**Create the push key (once):**

1. Go to [Apple Developer](https://developer.apple.com/account) → **Certificates, Identifiers & Profiles** → **Keys** → **+**.
2. Name it, e.g. `MessageListener push`, and tick **Apple Push Notifications service (APNs)**. If Apple asks which environment, choose **Sandbox & Production**, so that both development and standalone builds work. Then **Continue** → **Register**.
3. **Download** the `.p8` file. Apple lets you download it **only once**. Save it in `server/secrets/`.
4. Note the **Key ID** shown for the key, and your **Team ID** (top right of the page, or **Membership details**).
5. In `server/.env`, add:
   ```
   APNS_KEY_FILE=secrets/AuthKey_<KEYID>.p8
   APNS_KEY_ID=<KEYID>
   APNS_TEAM_ID=<TEAMID>
   APNS_BUNDLE_ID=com.fuelzone.messagelistener
   ```
6. Restart the server. http://localhost:8002/health should show `"apns": true`.

**Build and install on the iPhone:**

```bash
cd mobile
npx eas-cli@latest device:create          # register your iPhone; open the link it gives on the phone
npx eas-cli@latest build --platform ios --profile development
```

- **Sign-in and certificates:** it asks for your Apple ID and creates the certificates for you.
- **Push setup offers:** if it offers to set up push notifications or create a push key for Expo's push service, you can decline. The server uses your own key from above.
- **Installing:** when the build finishes, open the link on the registered iPhone.
- **Developer Mode:** iOS 16 and later also need **Settings → Privacy & Security → Developer Mode** turned on.

Then run step 6 and repeat step 8 on the iPhone.

**Building again later:** EAS keeps the certificates from the first build, so later builds need no Apple sign-in. When the build finishes, the command prints its install link:

```bash
cd mobile
npx eas-cli@latest build --platform ios --profile development --non-interactive
```

A new iPhone has to be added to the profile. Run `device:create` on it, then build without `--non-interactive` and sign in to Apple when asked.

**About the two Apple push servers:** development builds get *sandbox* push tokens, and `preview` and `production` builds get *production* ones. The app tells the server which kind it has, so you don't set this anywhere.

For a standalone iPhone install, use `--profile preview`. For TestFlight or the App Store, build with `--profile production`, then run `npx eas-cli@latest submit --platform ios`.

## Troubleshooting

| Problem | Fix |
|---------|-----|
| The installed app can't load the code ("Could not connect to development server", or it spins forever) | The phone and computer must be on the same Wi-Fi, and port 8081 must be allowed through the firewall (step 4). Guest Wi-Fi networks often block phones from reaching computers. As a last resort run `npx expo start --tunnel`, then set the server address yourself (step 7). |
| The address in the QR code / on screen is wrong (from a VPN, WSL, Hyper-V or VirtualBox network adapter) | Expo picked the wrong network adapter. Start Expo with the right address: `$env:REACT_NATIVE_PACKAGER_HOSTNAME="192.168.1.10"; npx expo start` (PowerShell) or `REACT_NATIVE_PACKAGER_HOSTNAME=192.168.1.10 npx expo start` (macOS/Linux). |
| The Android build fails mentioning `google-services.json` | The file is missing from `mobile/`, or the package name inside it isn't `com.fuelzone.messagelistener`. Download it again from the Firebase Android app (step 3). |
| `/health` shows `"fcm": false` | The server's startup log says why: `FIREBASE_CREDENTIALS` is unset, or the file is missing or isn't a service-account key. Fix it in `server/.env` and restart. |
| `/health` shows `"apns": false` | One of the four `APNS_*` settings is empty, or the `.p8` file is missing or damaged. The startup log names which. |
| The app says **Push needs the installed app, not Expo Go** | It's running in Expo Go. Open it in the development build instead (steps 5–6). |
| The app says **Notifications are off. Allow them in Settings** | Allow notifications for MessageListener in the phone's settings, then return to the app. It registers again by itself. |
| The app says **Couldn't turn on notifications** | The phone couldn't get a push token. On Android, the build may have been made without `google-services.json`, or the phone has no Google Play services. Rebuild after step 3, then reopen the app. |
| App stuck on **Can't reach the server, retrying…** | Open `<server address>/health` in the phone's browser. If that fails: is the server running with `python -m app` (and `HOST` not set to `127.0.0.1`), is port 8002 allowed through the firewall, and is the address on screen right (step 7)? |
| App shows **No server set** | It's a standalone build and `SERVER_URL_SETTING` in `mobile/src/config.js` was empty when it was built. Set it and build again. |
| `send.py` says `pushed to 0 device(s)` | No registered phone has a push token, or the push service for its platform isn't set up (`/health`), or Google/Apple refused the push. The server log has the reason. The message is still saved. |
| Messages show in the list but no banner on Android | Check that the *Incoming messages* notification category isn't muted. On Xiaomi, Samsung, Huawei and similar phones, set the app's battery use to *Unrestricted*. A force-stopped app gets no pushes until it's opened again. |
| iPhone: no banner, and the server log shows `BadDeviceToken` | The token and the server don't match: `APNS_BUNDLE_ID` differs from the app's bundle ID, or the push key isn't valid for that environment (step 10, choose Sandbox & Production). |
| iPhone: `InvalidProviderToken` in the server log | `APNS_KEY_ID` or `APNS_TEAM_ID` doesn't match the `.p8` key. |
| iPhone build fails: `Provisioning profile ... doesn't include the ... entitlement` | A plugin in `mobile/app.json` asks for an iPhone capability that the stored profile lacks. If the app doesn't use the capability, turn it off in the plugin's options. That's why `@clerk/expo` has `appleSignIn: false`: login is by emailed code, not Sign in with Apple. If the app does need it, build without `--non-interactive` and sign in to Apple, so EAS makes a new profile. |
| The project won't run after upgrading Expo | Run `npx expo install --fix` in `mobile/`, then make a new development build (step 5). |
| The Device ID changed | The ID is kept in the app's storage. Expo Go and the installed app have separate storage, so they show different IDs. Uninstalling the app (or clearing its data) clears it, so you get a new ID. Switching between the development and standalone builds keeps it. |
