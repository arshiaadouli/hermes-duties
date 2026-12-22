import React, { useCallback, useEffect, useRef, useState } from 'react';
import { AppState, Button, FlatList, Platform, Pressable, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { StatusBar } from 'expo-status-bar';
import * as Notifications from 'expo-notifications';
import { fetchMessages } from '../api';
import { SERVER_URL } from '../config';
import { getDeviceId } from '../deviceId';
import { handleActionResponse, setupNotifications, showActionBannerWhileOpen } from '../notifications';
import { startRegistration } from '../registration';
import { getWebPermission, requestWebPermission, showWebNotification } from '../webNotifications';
import {convertToLocalTime} from '../utils';
import { Image } from 'expo-image';
const STATUS_TEXT = {
  starting: 'Starting…',
  on: 'Notifications on',
  off: 'Notifications are off. Allow them in Settings',
  'expo-go': 'Push needs the installed app, not Expo Go',
  error: "Couldn't turn on notifications. Reopen the app to try again",
  offline: "Can't reach the server, retrying…",
  unconfigured: 'No server set',
  'web-off': 'Notifications are off',
  'web-blocked': 'Notifications are blocked. Allow them in the browser’s site settings',
  'web-unsupported': 'This browser has no notifications',
};

const toItem = m => ({
  id: m.id,
  title: m.title || 'Message',
  body: m.body ?? '',
  short_body: m.short_body ?? null,
  createdAt: Date.parse(m.created_at),
  // Links to the event's pictures ({ banner, detail, plate }); null for a text-only message.
  images: m.images ?? null,
});

// The id the server put in a push, from a tapped banner.
const tappedMessageId = response => {
  const request = response?.notification?.request;
  return request?.content?.data?.message_id ?? request?.trigger?.remoteMessage?.data?.message_id ?? null;
};

// Adds server messages to the list, once each, newest first.
function mergeMessages(current, incoming) {
  const byId = new Map(current.map(item => [item.id, item]));
  for (const m of incoming) {
    byId.set(m.id, toItem(m));
  }
  return [...byId.values()].sort(
    (a, b) => b.createdAt - a.createdAt || (a.id < b.id ? 1 : -1),
  );
}

// The picture on a message card: the small banner copy (the Details screen loads the
// large one), cached on disk like there. A picture that fails to load (offline, or the
// server deleted it) is left out rather than shown as a broken box.
function CardPicture({ images }) {
  const uri = images?.banner ?? images?.detail;
  const [failed, setFailed] = useState(false);
  if (!uri || failed) {
    return null;
  }
  return (
    <Image
      source={{ uri }}
      style={styles.photo}
      contentFit="cover"
      cachePolicy="disk"
      transition={200}
      accessibilityLabel="Camera picture of the event"
      onError={() => setFailed(true)}
    />
  );
}

export default function HomeScreen({navigation}) {
  const [deviceId, setDeviceId] = useState('');
  const [status, setStatus] = useState(SERVER_URL ? 'starting' : 'unconfigured');
  const [messages, setMessages] = useState([]);
  const [refreshing, setRefreshing] = useState(false);
  const deviceIdRef = useRef('');
  const seenRef = useRef(null); // ids already listed; null until the first load
  const [webPermission, setWebPermission] = useState(getWebPermission());

  // Messages arrive as pushes; the list itself always comes from the server.
  // Returns the server's list, or null when it could not be loaded.
  const loadHistory = useCallback(async () => {
    const id = deviceIdRef.current;
    if (!id || !SERVER_URL) {
      return null;
    }
    try {
      const list = await fetchMessages(id);
      // Browser banner for messages that turned up since the last load (the
      // first load only records what is already there).
      if (Platform.OS === 'web') {
        const seen = seenRef.current;
        seenRef.current = new Set([...(seen ?? []), ...list.map(m => m.id)]);
        if (seen) {
          list
            .filter(m => !seen.has(m.id))
            .reverse()
            .forEach(m => showWebNotification(toItem(m)));
        }
      }
      setMessages(current => mergeMessages(current, list));
      return list;
    } catch (e) {
      console.warn(e);
      return null;
    }
  }, []);

  // A banner was tapped: show the message it was about, with its pictures.
  // A press on one of its buttons (Accept / Decline) is handled instead, and opens nothing.
  const openTappedMessage = useCallback(
    async response => {
      const messageId = tappedMessageId(response);
      Notifications.clearLastNotificationResponse(); // so this tap is not handled twice
      if (handleActionResponse(response)) {
        return;
      }
      const list = await loadHistory();
      const message = messageId && list?.find(m => m.id === messageId);
      if (message) {
        navigation.navigate('Details', { message: toItem(message) });
      }
    },
    [loadHistory, navigation],
  );

  useEffect(() => {
    let registration = null;
    let unmounted = false;

    (async () => {
      await setupNotifications().catch(console.warn);
      const id = await getDeviceId();
      if (unmounted) {
        return;
      }
      deviceIdRef.current = id;
      setDeviceId(id);
      if (!SERVER_URL) {
        return;
      }
      // The app was closed and a banner tap started it: that tap came before any listener.
      if (Platform.OS !== 'web') {
        const launchedBy = Notifications.getLastNotificationResponse();
        if (launchedBy) {
          openTappedMessage(launchedBy);
        }
      }
      // Registers now and after every token change; loads the list each time.
      registration = startRegistration(id, { onStatus: setStatus, onRegistered: loadHistory });
    })().catch(console.warn);

    // Back in the foreground: register again (permission may have been turned
    // on in Settings meanwhile), which also reloads the list.
    const appStateSub = AppState.addEventListener('change', state => {
      if (state === 'active') {
        registration?.refresh();
      }
    });
    // A push arrived while the app is open, or a banner was tapped.
    // Browsers get no pushes; poll the list instead.
    const isWeb = Platform.OS === 'web';
    const pushSubs = isWeb
      ? []
      : [
          Notifications.addNotificationReceivedListener(notification => {
            loadHistory();
            showActionBannerWhileOpen(notification).catch(console.warn);
          }),
          Notifications.addNotificationResponseReceivedListener(openTappedMessage),
        ];
    const poll = isWeb ? setInterval(loadHistory, 5000) : null;

    return () => {
      unmounted = true;
      appStateSub.remove();
      pushSubs.forEach(sub => sub.remove());
      registration?.stop();
      clearInterval(poll); // does nothing when there is no poll
    };
  }, [loadHistory, openTappedMessage]);

  const onRefresh = useCallback(async () => {
    setRefreshing(true);
    await loadHistory();
    setRefreshing(false);
  }, [loadHistory]);

  const onEnableWeb = useCallback(async () => {
    setWebPermission(await requestWebPermission());
  }, []);

  let shownStatus = status;
  if (Platform.OS === 'web' && SERVER_URL) {
    shownStatus =
      webPermission === 'granted' ? 'on' : webPermission === 'default' ? 'web-off' : `web-${webPermission}`;
  }

  // The stack header already sits below the status bar, so no top inset here.
  return (
    <SafeAreaView style={styles.safeArea} edges={['left', 'right', 'bottom']}>
      <StatusBar style="dark" />
      <View style={styles.root}>
        <View style={styles.statusRow}>
          <View style={[styles.dot, shownStatus === 'on' ? styles.dotOn : styles.dotOff]} />
          <Text style={styles.heading}>{STATUS_TEXT[shownStatus]}</Text>
        </View>
        {Platform.OS === 'web' && webPermission === 'default' ? (
          <View style={styles.enable}>
            <Button title="Turn on notifications" onPress={onEnableWeb} />
          </View>
        ) : null}
        <Text style={styles.deviceId} selectable numberOfLines={1}>
          Device ID: {deviceId || 'loading…'}
        </Text>
        <Text style={styles.server} selectable numberOfLines={2}>
          {SERVER_URL
            ? `Server: ${SERVER_URL}`
            : 'Set SERVER_URL in src/config.js, or start the app with npx expo start.'}
        </Text>
        <FlatList
          data={messages}
          keyExtractor={m => m.id}
          refreshing={refreshing}
          onRefresh={SERVER_URL ? onRefresh : undefined}
          ListEmptyComponent={<Text style={styles.empty}>No messages yet.</Text>}
          renderItem={({ item }) => (
            <Pressable style={styles.card} onPress={() => navigation.navigate('Details', { message: item })}>
              <Text style={styles.title}>{item.title}</Text>
              {item.short_body ? (
                <Text>
                  {item.short_body}... <Text style={styles.viewMore}>View More</Text>
                </Text>
              ) : (
                <Text>{item.body}</Text>
              )}
              <Text style={styles.time}>{convertToLocalTime(item.createdAt)}</Text>
              <CardPicture images={item.images} />
            </Pressable>
          )}
        />
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safeArea: { flex: 1, backgroundColor: '#fff' },
  root: { flex: 1, padding: 16 },
  statusRow: { flexDirection: 'row', alignItems: 'center', marginBottom: 8 },
  dot: { width: 10, height: 10, borderRadius: 5, marginRight: 8 },
  dotOn: { backgroundColor: '#22a559' },
  dotOff: { backgroundColor: '#d0a21a' },
  heading: { flexShrink: 1, fontSize: 20, fontWeight: '600' },
  enable: { alignSelf: 'flex-start', marginBottom: 8 },
  deviceId: { fontSize: 12, color: '#666', marginBottom: 2 },
  server: { fontSize: 12, color: '#666', marginBottom: 16 },
  empty: { color: '#999', marginTop: 24, textAlign: 'center' },
  card: { padding: 12, borderRadius: 10, backgroundColor: '#f2f4f7', marginBottom: 10 },
  title: { fontWeight: '600', marginBottom: 4 },
  time: { fontSize: 11, color: '#888', marginTop: 6 },
  photo: { width: '100%', aspectRatio: 16 / 9, marginTop: 10, borderRadius: 8, backgroundColor: '#e3e6ea' },
  viewMore: { color: '#007aff' },
});
