This is the MessageListener mobile app: an Expo/React Native app in plain JavaScript (no TypeScript, no Expo Router). It receives push notifications (FCM on Android, APNs on iPhone), so it runs as a **development build** (`npx eas-cli@latest build --profile development`), not in Expo Go. Expo Go still opens it for screen work, but without push. Adding a library with native code is allowed; it needs a new development build. The server it talks to is in `../server`; `../RUN_APP.md` explains how to run it.

The app ID is `com.fuelzone.messagelistener` (`android.package` and `ios.bundleIdentifier` in `app.json`). It must match the Firebase Android app in `google-services.json` and the server's `APNS_BUNDLE_ID`.

## UI: shadcn

Screens are built from the shadcn components in `src/components/ui` (React Native Reusables on NativeWind) and styled with `className`, not `StyleSheet`. The theme colours are the CSS variables in `global.css`. To add a component, take its source from `https://reactnativereusables.com/r/nativewind/<name>.json`, remove the TypeScript types, and import `cn` from `src/lib/utils.js` by relative path. `expo-image` takes no `className`, so pictures keep a `style`. Icons come from `@expo/vector-icons` (`import MaterialIcons from "@expo/vector-icons/MaterialIcons"`), which is font-based and needs no new development build; the older ones are drawn as views (the X in `dialog.js`, the bars in `HeaderMenu.js`). Do not use `lucide-react-native`: it needs `react-native-svg`, which is not installed. A modal is a `FormDialog` or a `ConfirmDialog` from `src/components/dialogs.js` (its header shows how to open one); a new kind of dialog goes in that file, not in a screen. The Settings screen is one file per section in `src/screens/settings/`; the note at the top of `SettingsScreen.js` says how to add one.

## Expo has changed — do not trust your training data

Expo ships breaking changes every SDK release. APIs you remember are likely renamed, moved, or removed. Before writing any code that touches an Expo, EAS, or React Native API:

1. Read the major version of the `expo` package in `package.json`.
2. Fetch the matching versioned docs: `https://docs.expo.dev/versions/v<major>.0.0/`
3. For anything else, fetch https://docs.expo.dev/llms.txt — an index of all Expo docs with corrections to common LLM misconceptions. Follow its links to the specific page you need; never answer from memory.

## Commands

Use `bunx` instead of `npx` if the project uses bun (`bun.lock` present).

```bash
npx expo install <package>  # ALWAYS use instead of npm/yarn/pnpm/bun add — resolves SDK-compatible versions
npx expo start              # start the dev server
npx expo-doctor             # diagnose dependency and config issues
npx expo install --fix      # fix incompatible package versions
```

Before declaring a task done, run `npx expo-doctor` and `npx expo export --platform android --platform ios --output-dir <a temp folder>`, which compiles both bundles.

## Building with EAS

Use EAS to build, sign, and submit the app in the cloud (`eas build`, `eas submit`) and to ship over-the-air updates (`eas update`) — no local Xcode or Android Studio required. Run EAS CLI as `bunx eas-cli <command>` in Bun projects, or `npx eas-cli@latest <command>` otherwise; substitute that for bare `eas` in docs examples.
Docs: https://docs.expo.dev/eas/index.md

## Rules

- If `ios/` and `android/` directories do not exist, they are generated (Continuous Native Generation). Never create or edit them by hand — configure native behavior in `app.json` and config plugins.
- Expo Go only includes its bundled native modules. After adding a library with native code, the app needs a development build: `npx expo run:ios|android` locally, or `eas build --profile development`.
- Prefer recommended Expo modules over third-party libraries, and check your available skills before adding dependencies. Docs: https://docs.expo.dev/versions/latest/index.md
