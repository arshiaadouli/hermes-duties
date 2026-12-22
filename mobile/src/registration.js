import { Platform } from 'react-native';
import { registerDevice } from './api';
import { SERVER_URL } from './config';
import { getDeviceId } from './deviceId';
import { addPushTokenChangeListener, getPushRegistration } from './notifications';

const MAX_RETRY_DELAY_MS = 30000;

// Keeps this phone registered with the server: registers now, again whenever
// refresh() is called (the app came back to the foreground) or the push token
// changes, and retries while the server can't be reached, waiting 1s, 2s,
// 4s ... up to 30s between attempts.
//   userId           who is signed in on the phone; undefined when the app does not know
//   onStatus('on' | 'off' | 'expo-go' | 'error' | 'offline')
//   onRegistered()   after each successful registration
// Returns { refresh(), stop() }.
export function startRegistration(deviceId, { userId, onStatus, onRegistered }) {
  let stopped = false;
  let attempt = 0;
  let retryTimer = null;
  let run = 0; // a newer attempt makes an older one's result stale

  const register = async () => {
    clearTimeout(retryTimer);
    if (stopped) {
      return;
    }
    const thisRun = ++run;
    // A browser can't receive pushes and the server only knows android/ios,
    // so skip registering and just load the list.
    if (Platform.OS === 'web') {
      onStatus('off');
      onRegistered();
      return;
    }
    const push = await getPushRegistration();
    try {
      await registerDevice(deviceId, {
        platform: Platform.OS,
        pushToken: push.pushToken,
        apnsEnvironment: push.apnsEnvironment,
        userId,
      });
    } catch (e) {
      if (stopped || thisRun !== run) {
        return;
      }
      console.warn(e);
      onStatus('offline');
      const delay = Math.min(MAX_RETRY_DELAY_MS, 1000 * 2 ** attempt);
      attempt += 1;
      retryTimer = setTimeout(register, delay);
      return;
    }
    if (stopped || thisRun !== run) {
      return;
    }
    attempt = 0;
    onStatus(push.state);
    onRegistered();
  };

  const registerNow = () => {
    attempt = 0;
    register().catch(console.warn);
  };

  // Register first: nothing below may stop the app from registering and
  // loading its list.
  registerNow();

  let tokenSub = { remove() {} };
  try {
    tokenSub = addPushTokenChangeListener(registerNow);
  } catch (e) {
    console.warn('Not watching for push token changes', e);
  }

  return {
    refresh: registerNow,
    stop() {
      stopped = true;
      clearTimeout(retryTimer);
      tokenSub.remove();
    },
  };
}

// Nobody is signed in: the server forgets whose phone this is, so it gets no pushes meant
// for a notification's users. A browser is not registered, so there is nothing to forget.
// shortcut: tried once, so a sign-out while the server can't be reached leaves the phone the user's until the app next starts signed out or someone signs in; retry as startRegistration does if that matters.
export async function forgetUser() {
  if (Platform.OS === 'web' || !SERVER_URL) {
    return;
  }
  const push = await getPushRegistration();
  await registerDevice(await getDeviceId(), {
    platform: Platform.OS,
    pushToken: push.pushToken,
    apnsEnvironment: push.apnsEnvironment,
    userId: null,
  });
}
