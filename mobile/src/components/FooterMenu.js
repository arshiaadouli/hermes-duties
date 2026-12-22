import { useEffect, useRef, useState } from "react";
import {
  AccessibilityInfo,
  DeviceEventEmitter,
  Platform,
  Pressable,
  useWindowDimensions,
  View,
} from "react-native";
import Animated, {
  cubicBezier,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withSpring,
} from "react-native-reanimated";
import { Gesture, GestureDetector } from "react-native-gesture-handler";
import MaterialIcons from "@expo/vector-icons/MaterialIcons";

import { useSafeAreaInsets } from "react-native-safe-area-context";
import { useSelector } from "react-redux";
import { StackActions } from "@react-navigation/native";

import { Button } from "./ui/button";
import { Text } from "./ui/text";
import { cn, useKeyboardShown } from "../lib/utils";

// The theme's foreground (light and dark), muted-foreground and destructive: the icon font
// takes no className.
const ACTIVE = { light: "#0a0a0a", dark: "#fafafa" };
const INACTIVE = "#737373";
const DESTRUCTIVE = "#ef4444";
// The theme's card and border (the bar, calm), primary (the button it folds into, which
// stands out) and primary-foreground: animated colours take no className either.
const CARD = { light: "#ffffff", dark: "#0a0a0a" };
const BORDER = { light: "#e5e5e5", dark: "#262626" };
const PRIMARY = { light: "#171717", dark: "#fafafa" };
const ON_PRIMARY = { light: "#fafafa", dark: "#171717" };
// shadow-lg shadow-black/10, which the bar had as a className.
const SHADOW =
  "0 10px 15px -3px rgba(0, 0, 0, 0.1), 0 4px 6px -4px rgba(0, 0, 0, 0.1)";

// Also the order a sideways swipe moves through the pages.
const LINKS = [
  { name: "Home", icon: "home" },
  { name: "Back Office", icon: "insights" },
  { name: "Notifications", icon: "notifications" },
  { name: "Settings", icon: "settings" },
];

// What a sideways swipe on the page `name` does: step 1 goes to the page after it, -1 to the
// one before. Before the first page there is the drawer.
export function goToPageBeside(navigation, name, step) {
  const next = LINKS.findIndex((link) => link.name === name) + step;
  if (next < 0) {
    navigation.openDrawer();
  } else if (next < LINKS.length) {
    navigation.navigate(LINKS[next].name);
  }
}

const SCROLLED = "footerMenu.scrolled";
// The onScroll of every page that scrolls under the bar: a page moved down folds the bar into
// a round button, which only a press opens again.
export const hideFooterWhileScrolling = (e) =>
  DeviceEventEmitter.emit(SCROLLED, e?.nativeEvent?.contentOffset?.y ?? 0);

// How long the app goes untouched before the bar folds, in milliseconds.
const IDLE_AFTER = 5000;
const TOUCHED = "footerMenu.touched";
// Starts that time again, and only that: a touch does not open a folded bar. ThemeRoot calls
// it for every touch in the app.
export const footerTouched = () => DeviceEventEmitter.emit(TOUCHED);

// How far down a page must move in one go to fold the bar: a slip of the finger is less.
const FOLD_AFTER = 48;
// A scroll sends an event every frame, so a longer gap means a new move began.
const NEW_MOVE_AFTER = 200;
// How far the folded button must be dragged sideways to go to the page beside.
const SWIPE_AFTER = 40;
// The round button: 56 is easy to hit and covers little of the page.
const BUTTON = 56;
// Starts gently and settles softly over a long tail; the fold takes MORPH milliseconds.
const EASE = cubicBezier(0.45, 0, 0.2, 1);
const MORPH = 450;
// The links and the menu icon cross-fade: each starts before the other has gone, so the shape
// is never empty. FADE_OUT is the going one's time, the coming one starts after it overlaps.
const FADE_OUT = 200;
const FADE_IN_AFTER = 150;
// The bar fills the screen less 16 each side, at most max-w-md.
const SIDE = 16;
const MAX_WIDTH = 448;

// A change of `transitionProperty` that takes `duration` ms after `delay` ms, or happens at
// once for people who asked their phone for less motion (`still`).
const glide = (still, transitionProperty, duration, delay = 0) => ({
  transitionProperty,
  transitionDuration: still ? 0 : duration,
  transitionDelay: still ? 0 : delay,
  transitionTimingFunction: EASE,
});

// One entry of the bar: an icon over its label. grow, not flex-1: each is as wide as its
// label needs, and they share what room is left. In four equal parts "Notifications" does
// not fit on most phones (360 to 393 wide) and wraps onto a second line.
const ITEM = "h-auto grow flex-col gap-0.5 rounded-full px-1 py-1.5 sm:h-auto";

// The menu that floats over the bottom of every signed-in screen, with the pages of the
// drawer. A link's name is the name of its screen in App.js. It is drawn outside the screens
// (App.js), so it stays put while they change: `navigation` is the container's ref, and
// `current` the name of the screen that shows. A screen that scrolls leaves room for it under
// its last row. It is one shape that changes: a bar across the bottom while the user picks a
// page, and, once they scroll down to read, a round button at the bottom centre. The
// links fade as it folds and come back, with the current page still marked, as it opens.
export default function FooterMenu({ navigation, current }) {
  const { bottom } = useSafeAreaInsets();
  const { width } = useWindowDimensions();
  const colorScheme = useSelector((state) => state.colorScheme);
  const still = useReducedMotion();
  // Android moves the bottom of the window up with the keyboard, and the bar would ride on it.
  const typing = useKeyboardShown();
  // The whole bar, or the round button.
  const [open, setOpen] = useState(true);
  // Measured, as larger text in the phone's settings makes the bar taller.
  const [barHeight, setBarHeight] = useState(66);
  // The page's current move: where it last turned to go down, when its last event came, and
  // whether it is held from folding the bar.
  const move = useRef({ from: 0, last: 0, held: false });
  const idle = useRef();
  // The folded button follows a sideways drag by half, and springs home when let go.
  const drag = useSharedValue(0);
  const dragStyle = useAnimatedStyle(() => ({
    transform: [{ translateX: drag.value }],
  }));
  // dragged: this touch dragged the button, so it is not a press (a browser still sends one).
  // swiped: the page that opens came from a drag, which keeps the bar folded.
  const dragged = useRef(false);
  const swiped = useRef(false);

  const restartIdle = () => {
    clearTimeout(idle.current);
    idle.current = setTimeout(async () => {
      // With a screen reader the bar stays open: moving through the page with one is not a
      // touch the app sees. A browser always answers that there is one, so it is not asked.
      if (
        Platform.OS === "web" ||
        !(await AccessibilityInfo.isScreenReaderEnabled())
      ) {
        setOpen(false);
      }
    }, IDLE_AFTER);
  };
  // Held: a page still gliding on after the user opened the bar must not fold it at once.
  const show = () => {
    move.current.held = true;
    setOpen(true);
    restartIdle();
  };
  useEffect(() => {
    const touched = DeviceEventEmitter.addListener(TOUCHED, restartIdle);
    const sub = DeviceEventEmitter.addListener(SCROLLED, (offset) => {
      // A browser scrolls by wheel, without a touch. On a phone the finger already counted, and
      // a scroll without one is the page moving by itself (a live dashboard).
      if (Platform.OS === "web") {
        restartIdle();
      }
      const m = move.current;
      // Pulled past the top (to refresh) and springing back is not a move down.
      const y = Math.max(0, offset);
      const now = Date.now();
      if (now - m.last > NEW_MOVE_AFTER) {
        m.from = y;
        m.held = false;
      }
      m.last = now;
      m.from = Math.min(m.from, y);
      if (!m.held && y - m.from > FOLD_AFTER) {
        setOpen(false);
      }
    });
    return () => {
      clearTimeout(idle.current);
      touched.remove();
      sub.remove();
    };
  }, []);
  // A page that opens shows the whole bar, also when no touch opened it (a tapped notification),
  // but not when a drag of the folded button opened it, so the drags can go on through the pages.
  useEffect(() => {
    if (swiped.current) {
      swiped.current = false;
    } else {
      show();
    }
  }, [current]);
  // popTo: back to the drawer (off Details if that is open), showing this page.
  const go = (name) =>
    navigation.dispatch(StackActions.popTo("Main", { screen: name }));
  // The folded button dragged left or right goes to the page left or right of this one in the
  // bar. Past either end, and on Details (not in the bar), it only springs back.
  const here = LINKS.findIndex((link) => link.name === current);
  const swipe = Gesture.Pan()
    .runOnJS(true)
    .enabled(!open)
    // Sideways only, past a slip of the finger.
    .activeOffsetX([-15, 15])
    .failOffsetY([-15, 15])
    .onBegin(() => {
      dragged.current = false;
    })
    .onStart(() => {
      dragged.current = true;
    })
    .onUpdate(({ translationX }) => {
      drag.value = translationX / 2;
    })
    .onEnd(({ translationX }, success) => {
      const next = here >= 0 && LINKS[here + Math.sign(translationX)];
      if (success && next && Math.abs(translationX) > SWIPE_AFTER) {
        swiped.current = true;
        go(next.name);
      }
    })
    .onFinalize(() => {
      drag.value = withSpring(0);
    });
  if (typing) {
    return null;
  }

  const barWidth = Math.min(width - 2 * SIDE, MAX_WIDTH);
  return (
    <>
      {/* Centres the bar and the button alike, so the shape narrows evenly from both sides.
          box-none: a press beside it goes to the screen under it. Moved by a drag of the button. */}
      <Animated.View
        style={[
          {
            position: "absolute",
            left: 0,
            right: 0,
            bottom: bottom + 12,
            alignItems: "center",
            pointerEvents: "box-none",
          },
          dragStyle,
        ]}
      >
        {/* Not overflow-hidden, which would cut off the shadow on an iPhone: the view inside clips. */}
        <Animated.View
          style={{
            width: open ? barWidth : BUTTON,
            height: open ? barHeight : BUTTON,
            borderRadius: 9999,
            borderWidth: 1,
            borderColor: open ? BORDER[colorScheme] : PRIMARY[colorScheme],
            backgroundColor: open ? CARD[colorScheme] : PRIMARY[colorScheme],
            boxShadow: SHADOW,
            ...glide(
              still,
              ["width", "height", "borderColor", "backgroundColor"],
              MORPH,
            ),
          }}
        >
          {/* items-center: the links keep their width and stay centred as the bar narrows round
              them. They fade first as it folds, and last as it opens. Hidden from screen readers
              while folded. */}
          <View className="absolute inset-0 items-center overflow-hidden rounded-full">
            <Animated.View
              aria-hidden={!open}
              style={{
                width: barWidth - 2,
                opacity: open ? 1 : 0,
                pointerEvents: open ? "auto" : "none",
                ...glide(
                  still,
                  "opacity",
                  open ? MORPH - FADE_IN_AFTER : FADE_OUT,
                  open ? FADE_IN_AFTER : 0,
                ),
              }}
            >
              <View
                className="flex-row gap-1 p-1.5"
                // + 2: the border round it.
                onLayout={(e) => setBarHeight(e.nativeEvent.layout.height + 2)}
              >
                {LINKS.map(({ name, icon }) => {
                  const active = current === name;
                  return (
                    <Button
                      key={name}
                      variant="ghost"
                      role="link"
                      aria-selected={active}
                      focusable={open}
                      className={cn(ITEM, active && "bg-accent")}
                      onPress={() => go(name)}
                    >
                      <MaterialIcons
                        name={icon}
                        size={22}
                        color={active ? ACTIVE[colorScheme] : INACTIVE}
                      />
                      <Text
                        className={cn(
                          "text-xs",
                          !active && "text-muted-foreground",
                        )}
                      >
                        {name}
                      </Text>
                    </Button>
                  );
                })}
              </View>
            </Animated.View>
          </View>
          {/* The folded form: the menu icon, which grows in as the links fade. */}
          <GestureDetector gesture={swipe}>
            <Animated.View
              aria-hidden={open}
              style={{
                position: "absolute",
                top: 0,
                right: 0,
                bottom: 0,
                left: 0,
                opacity: open ? 0 : 1,
                transform: [{ scale: open ? 0.8 : 1 }],
                pointerEvents: open ? "none" : "auto",
                ...glide(
                  still,
                  ["opacity", "transform"],
                  open ? FADE_OUT : MORPH - FADE_IN_AFTER,
                  open ? 0 : FADE_IN_AFTER,
                ),
              }}
            >
              <Pressable
                role="button"
                aria-label="Open menu"
                focusable={!open}
                className="flex-1 items-center justify-center rounded-full active:opacity-70"
                onPress={() => {
                  if (!dragged.current) {
                    show();
                  }
                }}
              >
                <MaterialIcons
                  name="menu"
                  size={26}
                  color={ON_PRIMARY[colorScheme]}
                />
              </Pressable>
            </Animated.View>
          </GestureDetector>
        </Animated.View>
      </Animated.View>
      {/* Asked first: here Sign out is one press away, beside the links, and signing in again takes a code. */}
    </>
  );
}
