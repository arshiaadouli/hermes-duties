import { Platform } from 'react-native';
import Constants, { ExecutionEnvironment } from 'expo-constants';
import * as Application from 'expo-application';
import * as Notifications from 'expo-notifications';

// The server's FCM pushes name this channel; the app.json plugin makes it the
// default too, for a push that arrives before the app has run once.
export const CHANNEL_ID = 'messages';

// The second type of notification has Accept and Decline buttons. The server's push only
// names the category; the buttons themselves are registered here, so the id must match
// ACTION_CATEGORY in server/app/push.py.
export const ACTION_CATEGORY = 'accept_decline';
export const ACCEPT_ACTION = 'accept';
export const DECLINE_ACTION = 'decline';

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

  await registerActionButtons();

  const { status } = await Notifications.getPermissionsAsync();
  if (status !== 'granted') {
    await Notifications.requestPermissionsAsync();
  }
}

// Registers the buttons under ACTION_CATEGORY. Android keeps them on the phone, so a push
// that arrives while the app is closed still gets them. A failure only costs the buttons,
// not the permission prompt after it.
async function registerActionButtons() {
  if (Platform.OS === 'web') {
    return;
  }
  try {
    // opensAppToForeground: a press brings the app up, so its JavaScript is running to log
    // the press. Once a press only has to call the server, turn it off and handle it in a
    // background task instead.
    await Notifications.setNotificationCategoryAsync(ACTION_CATEGORY, [
      { identifier: ACCEPT_ACTION, buttonTitle: 'Accept', options: { opensAppToForeground: true } },
      { identifier: DECLINE_ACTION, buttonTitle: 'Decline', options: { opensAppToForeground: true } },
    ]);
  } catch (e) {
    console.warn('Could not set up the Accept / Decline buttons', e);
  }
}

// Call with every response (a tap on a banner or on one of its buttons). Returns true if it
// was a press on Accept or Decline, which is all this does with it for now: log it.
export function handleActionResponse(response) {
  const action = response?.actionIdentifier;
  if (action !== ACCEPT_ACTION && action !== DECLINE_ACTION) {
    return false;
  }
  console.log(action);
  return true;
}

// Android only. A push with buttons is data-only (FCM's own banner can't have buttons), and
// expo-notifications shows data-only pushes itself only while the app is closed or in the
// background. With the app open it just reports the push, so show the banner here, with
// the same buttons. An iPhone shows the push itself either way.
// Call with every notification that arrives while the app is open.
export async function showActionBannerWhileOpen(notification) {
  const { content, trigger } = notification.request;
  if (Platform.OS !== 'android' || trigger?.type !== 'push' || content.categoryIdentifier !== ACTION_CATEGORY) {
    return;
  }
  // The copy is a local notification, not a push, so it can't come back through here.
  await Notifications.scheduleNotificationAsync({
    content: {
      title: content.title,
      body: content.body,
      data: content.data,
      categoryIdentifier: ACTION_CATEGORY,
    },
    trigger: { channelId: CHANNEL_ID },
  });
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
