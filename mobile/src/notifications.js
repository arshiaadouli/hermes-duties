import { Platform } from 'react-native';
import Constants, { ExecutionEnvironment } from 'expo-constants';
import * as Application from 'expo-application';
import * as Notifications from 'expo-notifications';

// The server's FCM pushes name this channel; the app.json plugin makes it the
// default too, for a push that arrives before the app has run once.
export const CHANNEL_ID = 'messages';

// Show banners even while the app is open in the foreground (the default is
// to show nothing). Pushes that arrive while the app is closed are shown by
// the system on its own.
Notifications.setNotificationHandler({
  handleNotification: async () => ({
    shouldShowBanner: true,
    shouldShowList: true,
    shouldPlaySound: true,
    shouldSetBadge: false,
  }),
});

// Call once on app start. On Android, creates a heads-up channel so messages
// pop on screen. Then asks for permission (Android 13+ and iOS). On Android
// the channel has to exist before the permission prompt can appear, and
// before asking for a push token.
export async function setupNotifications() {
  if (Platform.OS === 'android') {
    // No `sound` option: leaving it out gives the phone's default notification
    // sound. A string there names a sound file bundled with the app, so
    // 'default' would make expo-notifications look for a file called "default".
    await Notifications.setNotificationChannelAsync(CHANNEL_ID, {
      name: 'Incoming messages',
      importance: Notifications.AndroidImportance.HIGH,
      vibrationPattern: [0, 250, 250, 250],
    });
  }

  const { status } = await Notifications.getPermissionsAsync();
  if (status !== 'granted') {
    await Notifications.requestPermissionsAsync();
  }
}

// What to tell the server about this phone's push setup:
//   state 'on'       pushToken is the FCM (Android) or APNs (iPhone) token
//   state 'off'      notifications not allowed; pushToken null clears the server's copy
//   state 'expo-go'  running inside Expo Go, which can't receive this server's
//                    pushes; pushToken null
//   state 'error'    the token request failed this time; pushToken is left
//                    undefined so the server keeps whatever it has
// apnsEnvironment: on iPhone, which Apple push server the token belongs to
// ('development' builds vs 'production' ones); null elsewhere.
export async function getPushRegistration() {
  const apnsEnvironment = await getApnsEnvironment();

  if (Constants.executionEnvironment === ExecutionEnvironment.StoreClient) {
    return { state: 'expo-go', pushToken: null, apnsEnvironment };
  }

  const { status } = await Notifications.getPermissionsAsync();
  if (status !== 'granted') {
    return { state: 'off', pushToken: null, apnsEnvironment };
  }

  try {
    const token = await Notifications.getDevicePushTokenAsync();
    lastPushToken = token.data;
    return { state: 'on', pushToken: token.data, apnsEnvironment };
  } catch (e) {
    console.warn('Could not get a push token', e);
    return { state: 'error', pushToken: undefined, apnsEnvironment };
  }
}

async function getApnsEnvironment() {
  if (Platform.OS !== 'ios') {
    return null;
  }
  try {
    return await Application.getIosPushNotificationServiceEnvironmentAsync();
  } catch {
    return null; // the server then uses production
  }
}

// The push token this app last got or was told about.
// On Android, getDevicePushTokenAsync also fires the push token listener with
// the token it returns. A listener that registers again on every event would
// then fetch the token, fire the event, and register again without end; only a
// token different from this one is a change.
let lastPushToken = null;

// Calls back with the new token whenever the OS replaces it.
// Returns a subscription with remove().
export function addPushTokenChangeListener(callback) {
  // Expo Go has no push token to change, and on Android expo-notifications
  // throws if asked to listen for one there.
  if (Constants.executionEnvironment === ExecutionEnvironment.StoreClient) {
    return { remove() {} };
  }
  return Notifications.addPushTokenListener(token => {
    if (token.data === lastPushToken) {
      return;
    }
    lastPushToken = token.data;
    callback(token.data);
  });
}
