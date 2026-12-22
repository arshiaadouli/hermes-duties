import AsyncStorage from "@react-native-async-storage/async-storage";

// The one place the app reads and writes what it keeps on the phone (in a browser: localStorage).
// Values are strings; each caller turns its own data into one (JSON.stringify) and back.
export const getItem = (key) => AsyncStorage.getItem(key);
export const setItem = (key, value) => AsyncStorage.setItem(key, value);
export const removeItem = (key) => AsyncStorage.removeItem(key);
