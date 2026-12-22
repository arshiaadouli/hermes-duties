import { useEffect, useState } from 'react';
import { Keyboard } from 'react-native';
import { clsx } from 'clsx';
import { twMerge } from 'tailwind-merge';

// Joins class names; when two set the same thing (p-2 then p-4), the later one wins.
export function cn(...inputs) {
  return twMerge(clsx(inputs));
}

// Whether the keyboard is up. Android moves the bottom of the window up with the keyboard, and
// what floats there (the theme button) would ride on it.
export function useKeyboardShown() {
  const [shown, setShown] = useState(false);
  useEffect(() => {
    const subs = [
      Keyboard.addListener("keyboardDidShow", () => setShown(true)),
      Keyboard.addListener("keyboardDidHide", () => setShown(false)),
    ];
    return () => subs.forEach((sub) => sub.remove());
  }, []);
  return shown;
}
