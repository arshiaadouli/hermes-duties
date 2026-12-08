import { Platform } from 'react-native';
import { registerDevice } from './api';
import { addPushTokenChangeListener, getPushRegistration } from './notifications';

const MAX_RETRY_DELAY_MS = 30000;

// Keeps this phone registered with the server: registers now, again whenever
// refresh() is called (the app came back to the foreground) or the push token
// changes, and retries while the server can't be reached, waiting 1s, 2s,
// 4s ... up to 30s between attempts.
//   onStatus('on' | 'off' | 'expo-go' | 'error' | 'offline')
//   onRegistered()   after each successful registration
// Returns { refresh(), stop() }.
export function startRegistration(deviceId, { onStatus, onRegistered }) {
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

  // Register first: nothing below may stop the app from registering and
  // loading its list.
  register().catch(console.warn);

  let tokenSub = { remove() {} };
  try {
    tokenSub = addPushTokenChangeListener(() => {
      attempt = 0;
      register().catch(console.warn);
    });
  } catch (e) {
    console.warn('Not watching for push token changes', e);
  }

  return {
    refresh() {
      attempt = 0;
      register().catch(console.warn);
    },
    stop() {
      stopped = true;
      clearTimeout(retryTimer);
      tokenSub.remove();
    },
  };
}
