import Constants from 'expo-constants';
import { Platform } from 'react-native';

// Address of the FastAPI server in ../server, for example
// 'http://192.168.1.10:8000' or 'http://100.101.102.103:8000' (Tailscale).
// The phone has to reach it, so never use "localhost" here.
//
// Leave it empty while developing with `npx expo start` and the server on the
// same computer: the app then uses that computer's address, port SERVER_PORT.
// Standalone builds (EAS Build) have no such computer, so set it before
// building one.
const SERVER_URL_SETTING = 'http://192.168.15.154:8002';

// 8002 because ports 8000 and 8001 are taken on the development computer.
const SERVER_PORT = 8002;

// "192.168.1.10:8081" while the app is loaded from `npx expo start`.
const devHost = Constants.expoConfig?.hostUri?.split(':')[0];

// In a browser (npm run web, or an exported build) the server is on the same
// host that served the page, port SERVER_PORT.
const webHost = Platform.OS === 'web' && typeof window !== 'undefined' ? window.location.hostname : '';

export const SERVER_URL =
  SERVER_URL_SETTING ||
  (devHost ? `http://${devHost}:${SERVER_PORT}` : webHost ? `http://${webHost}:${SERVER_PORT}` : '');

// Clerk's Publishable key ('pk_test_...' or 'pk_live_...'). Clerk keeps the
// signed-in session; the emailed login code is checked by our own server.
// `npx clerk env pull` writes it to mobile/.env.local, which `npx expo start` reads.
// That file is not sent to EAS Build, so before building a standalone app put the
// key in place of the '' below. It is not a secret; the Secret key belongs in
// server/.env only.
export const CLERK_PUBLISHABLE_KEY = process.env.EXPO_PUBLIC_CLERK_PUBLISHABLE_KEY || '';

// The server's API_KEY (server/.env), for the calls in api.js that need one. Set it in
// mobile/.env.local as EXPO_PUBLIC_API_KEY.
// shortcut: anyone who has the app or its web page can read this key out of the bundle and make every admin call with it; before giving a build to anyone, have the server check the user's Clerk session instead.
export const API_KEY = process.env.EXPO_PUBLIC_API_KEY || '';
