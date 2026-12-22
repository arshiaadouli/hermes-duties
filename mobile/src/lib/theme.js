import { vars } from "nativewind";

// The colours of global.css, light and dark, for the root view in App.js (ThemeRoot) to hand
// to every screen. NativeWind's own dark mode follows the phone's appearance, and switching
// that (Appearance.setColorScheme) restarts the app in Expo Go and is then put back to light.
// shortcut: a copy of global.css, so a colour changed there must be changed here too; drop it if NativeWind gets a dark mode that does not go through the phone.
export const THEME = {
  light: vars({
    "--background": "215 20% 90%",
    "--foreground": "0 0% 3.9%",
    "--card": "0 0% 100%",
    "--card-foreground": "0 0% 3.9%",
    "--popover": "0 0% 100%",
    "--popover-foreground": "0 0% 3.9%",
    "--primary": "0 0% 9%",
    "--primary-foreground": "0 0% 98%",
    "--secondary": "0 0% 96.1%",
    "--secondary-foreground": "0 0% 9%",
    "--muted": "0 0% 96.1%",
    "--muted-foreground": "0 0% 45.1%",
    "--accent": "0 0% 96.1%",
    "--accent-foreground": "0 0% 9%",
    "--destructive": "0 84.2% 60.2%",
    "--border": "0 0% 89.8%",
    "--input": "0 0% 89.8%",
    "--ring": "0 0% 63%",
  }),
  dark: vars({
    "--background": "0 0% 3.9%",
    "--foreground": "0 0% 98%",
    "--card": "0 0% 3.9%",
    "--card-foreground": "0 0% 98%",
    "--popover": "0 0% 3.9%",
    "--popover-foreground": "0 0% 98%",
    "--primary": "0 0% 98%",
    "--primary-foreground": "0 0% 9%",
    "--secondary": "0 0% 14.9%",
    "--secondary-foreground": "0 0% 98%",
    "--muted": "0 0% 14.9%",
    "--muted-foreground": "0 0% 63.9%",
    "--accent": "0 0% 14.9%",
    "--accent-foreground": "0 0% 98%",
    "--destructive": "0 70.9% 59.4%",
    "--border": "0 0% 14.9%",
    "--input": "0 0% 14.9%",
    "--ring": "300 0% 45%",
  }),
};
