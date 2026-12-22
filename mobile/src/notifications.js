import { Platform } from 'react-native';
import Constants, { ExecutionEnvironment } from 'expo-constants';
import * as Application from 'expo-application';
import * as Notifications from 'expo-notifications';

// The server's FCM pushes name this channel; the app.json plugin makes it the
// default too, for a push that arrives before the app has run once.
export const CHANNEL_ID = 'messages';

// A set of buttons, and what a press on each one does.
//   id       what the phone reports when the button is pressed
//   title    the text on the button
//   onPress  called with the id of the message the banner was about
const ACCEPT_DECLINE = [
  { id: 'accept', title: 'Accept', onPress: (messageId) => console.log('accept', messageId) },
  { id: 'decline', title: 'Decline', onPress: (messageId) => console.log('decline', messageId) },
];

// Which buttons a message's banner gets, by the type of application the message is about.
// The type is the application's slug with "-" written "_" (anpr-gated is anpr_gated here):
// the server's push names it as the banner's category (action_category in
// server/app/push.py), so the phone picks the buttons even while the app is closed.
// To give a type its own buttons, put its own list in place of ACCEPT_DECLINE.
// An application type that is not listed gets a banner without buttons. The phone keeps
// the buttons from the app's last start, so a change here shows once the app has been
// opened again.
const ACTION_CATEGORIES = {
  accept_decline: ACCEPT_DECLINE, // a message about no application
  anpr_gated: ACCEPT_DECLINE,
  petrol_spy: ACCEPT_DECLINE,
  price_board: ACCEPT_DECLINE,
};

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

// Registers every category's buttons. Android keeps them on the phone, so a push that
// arrives while the app is closed still gets them. A failure only costs that category's
// buttons, not the permission prompt after it.
async function registerActionButtons() {
  if (Platform.OS === 'web') {
    return;
  }
  for (const [category, buttons] of Object.entries(ACTION_CATEGORIES)) {
    try {
      await Notifications.setNotificationCategoryAsync(
        category,
        // opensAppToForeground: a press brings the app up, so its JavaScript is running to
        // call onPress. For a press that must not open the app, turn it off and handle the
        // press in a background task instead.
        buttons.map(({ id, title }) => ({
          identifier: id,
          buttonTitle: title,
          options: { opensAppToForeground: true },
        })),
      );
    } catch (e) {
      console.warn(`Could not set up the ${category} buttons`, e);
    }
  }
}

// Call with every response (a tap on a banner or on one of its buttons) and the id of the
// message the banner was about. A press on a button calls that button's onPress and returns
// true; a tap on the banner itself returns false.
export function handleActionResponse(response, messageId) {
  const category = response?.notification?.request?.content?.categoryIdentifier;
  const button = ACTION_CATEGORIES[category]?.find((b) => b.id === response.actionIdentifier);
  if (!button) {
    return false;
  }
  button.onPress(messageId);
  return true;
}

// Android only. A push with buttons is data-only (FCM's own banner can't have buttons), and
// expo-notifications shows data-only pushes itself only while the app is closed or in the
// background. With the app open it just reports the push, so show the banner here, with
// the buttons of its category (none, for an application type that is not listed). An iPhone
// shows the push itself either way.
// Call with every notification that arrives while the app is open.
export async function showActionBannerWhileOpen(notification) {
  const { content, trigger } = notification.request;
  if (Platform.OS !== 'android' || trigger?.type !== 'push' || !content.categoryIdentifier) {
    return;
  }
  // The copy is a local notification, not a push, so it can't come back through here.
  await Notifications.scheduleNotificationAsync({
    content: {
      title: content.title,
      body: content.body,
      data: content.data,
      categoryIdentifier: content.categoryIdentifier,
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
