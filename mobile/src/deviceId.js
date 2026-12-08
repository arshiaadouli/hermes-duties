import AsyncStorage from '@react-native-async-storage/async-storage';

const STORAGE_KEY = 'messageListener.deviceId';
const ALPHABET = 'abcdefghijklmnopqrstuvwxyz0123456789';

// A random id made on first launch and kept across restarts. The app shows it
// on screen; pass it to server/send.py to message just this phone.
export async function getDeviceId() {
  const saved = await AsyncStorage.getItem(STORAGE_KEY);
  if (saved) {
    return saved;
  }
  let id = '';
  for (let i = 0; i < 20; i++) {
    id += ALPHABET[Math.floor(Math.random() * ALPHABET.length)];
  }
  await AsyncStorage.setItem(STORAGE_KEY, id);
  return id;
}
