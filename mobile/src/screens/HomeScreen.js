import React, { useCallback, useEffect, useRef, useState } from 'react';
import { AppState, FlatList, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { StatusBar } from 'expo-status-bar';
import * as Notifications from 'expo-notifications';
import { fetchMessages } from '../api';
import { SERVER_URL } from '../config';
import { getDeviceId } from '../deviceId';
import { setupNotifications } from '../notifications';
import { startRegistration } from '../registration';

const STATUS_TEXT = {
  starting: 'Starting…',
  on: 'Notifications on',
  off: 'Notifications are off. Allow them in Settings',
  'expo-go': 'Push needs the installed app, not Expo Go',
  error: "Couldn't turn on notifications. Reopen the app to try again",
  offline: "Can't reach the server, retrying…",
  unconfigured: 'No server set',
};

const toItem = m => ({
  id: m.id,
  title: m.title || 'Message',
  body: m.body ?? '',
  createdAt: Date.parse(m.created_at),
});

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

export default function HomeScreen() {
  const [deviceId, setDeviceId] = useState('');
  const [status, setStatus] = useState(SERVER_URL ? 'starting' : 'unconfigured');
  const [messages, setMessages] = useState([]);
  const [refreshing, setRefreshing] = useState(false);
  const deviceIdRef = useRef('');

  // Messages arrive as pushes; the list itself always comes from the server.
  const loadHistory = useCallback(async () => {
    const id = deviceIdRef.current;
    if (!id || !SERVER_URL) {
      return;
    }
    try {
      const list = await fetchMessages(id);
      setMessages(current => mergeMessages(current, list));
    } catch (e) {
      console.warn(e);
    }
  }, []);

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
    const receivedSub = Notifications.addNotificationReceivedListener(() => loadHistory());
    const responseSub = Notifications.addNotificationResponseReceivedListener(() => loadHistory());

    return () => {
      unmounted = true;
      appStateSub.remove();
      receivedSub.remove();
      responseSub.remove();
      registration?.stop();
    };
  }, [loadHistory]);

  const onRefresh = useCallback(async () => {
    setRefreshing(true);
    await loadHistory();
    setRefreshing(false);
  }, [loadHistory]);

  // The stack header already sits below the status bar, so no top inset here.
  return (
    <SafeAreaView style={styles.safeArea} edges={['left', 'right', 'bottom']}>
      <StatusBar style="dark" />
      <View style={styles.root}>
        <View style={styles.statusRow}>
          <View style={[styles.dot, status === 'on' ? styles.dotOn : styles.dotOff]} />
          <Text style={styles.heading}>{STATUS_TEXT[status]}</Text>
        </View>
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
            <View style={styles.card}>
              <Text style={styles.title}>{item.title}</Text>
              <Text>{item.body}</Text>
              <Text style={styles.time}>{new Date(item.createdAt).toLocaleString()}</Text>
            </View>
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
  deviceId: { fontSize: 12, color: '#666', marginBottom: 2 },
  server: { fontSize: 12, color: '#666', marginBottom: 16 },
  empty: { color: '#999', marginTop: 24, textAlign: 'center' },
  card: { padding: 12, borderRadius: 10, backgroundColor: '#f2f4f7', marginBottom: 10 },
  title: { fontWeight: '600', marginBottom: 4 },
  time: { fontSize: 11, color: '#888', marginTop: 6 },
});
