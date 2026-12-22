import { getItem, setItem } from './localStorage';

const STORAGE_KEY = 'messageListener.deviceId';
const ALPHABET = 'abcdefghijklmnopqrstuvwxyz0123456789';

// A random id made on first launch and kept across restarts. The app shows it
// on screen; pass it to server/send.py to message just this phone.
export async function getDeviceId() {
  const saved = await getItem(STORAGE_KEY);
  if (saved) {
    return saved;
  }
  let id = '';
  for (let i = 0; i < 20; i++) {
    id += ALPHABET[Math.floor(Math.random() * ALPHABET.length)];
  }
  await setItem(STORAGE_KEY, id);
  return id;
}
