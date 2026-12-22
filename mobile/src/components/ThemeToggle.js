import { useEffect } from "react";
import { Platform, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { useDispatch, useSelector } from "react-redux";
import { getItem, setItem } from "../localStorage";
import { StatusBar } from "expo-status-bar";
import MaterialIcons from "@expo/vector-icons/MaterialIcons";
import { Button } from "./ui/button";
import { footerTouched } from "./FooterMenu";
import { useKeyboardShown } from "../lib/utils";
import { THEME } from "../lib/theme";
import { setColorScheme, store } from "../store";

const STORAGE_KEY = "colorScheme";

// The theme's primary-foreground in each mode: the icon font takes no className.
const ICON = { light: "#fafafa", dark: "#171717" };

// The choice is kept on the phone, and put back as the app starts.
getItem(STORAGE_KEY)
  .then((saved) => saved === "dark" && store.dispatch(setColorScheme("dark")))
  .catch(console.warn);

// Around the whole app (App.js): gives every screen the colours of the mode in the store.
// In a browser the `dark` class on the page does the same for what is drawn outside this view
// (an open dialog) and for the dark: classes of src/components/ui.
export function ThemeRoot({ children }) {
  const colorScheme = useSelector((state) => state.colorScheme);
  useEffect(() => {
    if (Platform.OS === "web") {
      document.documentElement.classList.toggle("dark", colorScheme === "dark");
    }
  }, [colorScheme]);
  return (
    <View
      className="flex-1 bg-background"
      style={THEME[colorScheme]}
      // Asked at the start of every touch or click, before what is under it. false: only
      // looked at, so the touch still goes there.
      onStartShouldSetResponderCapture={() => {
        footerTouched();
        return false;
      }}
    >
      <StatusBar style={colorScheme === "dark" ? "light" : "dark"} />
      {children}
    </View>
  );
}

// The round button in the bottom right of every screen that swaps light and dark mode.
// `raised`: the footer menu shows, so it sits above it.
export default function ThemeToggle({ raised }) {
  const colorScheme = useSelector((state) => state.colorScheme);
  const dispatch = useDispatch();
  const { bottom } = useSafeAreaInsets();
  const typing = useKeyboardShown();
  if (typing) {
    return null;
  }

  const dark = colorScheme === "dark";
  const toggle = () => {
    const next = dark ? "light" : "dark";
    dispatch(setColorScheme(next));
    setItem(STORAGE_KEY, next).catch(console.warn);
  };
  return (
    // 90: the footer menu is 66 tall and 12 off the bottom, and this keeps 12 above it.
    <View
      className="absolute right-4"
      style={{ bottom: bottom + (raised ? 90 : 12) }}
    >
      <Button
        size="icon"
        className="h-12 w-12 rounded-full shadow-lg shadow-black/30 sm:h-12 sm:w-12"
        accessibilityLabel={dark ? "Switch to light mode" : "Switch to dark mode"}
        onPress={toggle}
      >
        <MaterialIcons
          name={dark ? "light-mode" : "dark-mode"}
          size={24}
          color={ICON[colorScheme]}
        />
      </Button>
    </View>
  );
}
