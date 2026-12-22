import "./global.css";
import * as React from "react";
import { ActivityIndicator, Platform, View } from "react-native";
import {
  Gesture,
  GestureDetector,
  GestureHandlerRootView,
} from "react-native-gesture-handler";
import { Image } from "expo-image";
import {
  createNavigationContainerRef,
  DarkTheme,
  DefaultTheme,
  NavigationContainer,
} from "@react-navigation/native";
import { createNativeStackNavigator } from "@react-navigation/native-stack";
import {
  createDrawerNavigator,
  DrawerContentScrollView,
  DrawerItem,
  DrawerItemList,
  getDrawerStatusFromState,
} from "@react-navigation/drawer";
import {
  initialWindowMetrics,
  SafeAreaProvider,
} from "react-native-safe-area-context";
import { ClerkProvider, useAuth } from "@clerk/expo";
import { tokenCache } from "@clerk/expo/token-cache";
import { PortalHost } from "@rn-primitives/portal";
import { Provider, useSelector } from "react-redux";
import { useFonts } from "expo-font";
import { Fraunces_500Medium } from "@expo-google-fonts/fraunces/500Medium";
import { CLERK_PUBLISHABLE_KEY } from "./src/config";
import { loadAccount, setAccount, store } from "./src/store";
import { forgetUser } from "./src/registration";
import NotificationScreen from "./src/screens/NotificationScreen";
import HomeScreen from "./src/screens/HomeScreen";
import DetailsScreen from "./src/screens/DetailsScreen";
import LoginScreen from "./src/screens/LoginScreen";
import SettingsScreen from "./src/screens/SettingsScreen";
import OtpScreen from "./src/screens/OtpScreen";
import FooterMenu, { goToPageBeside } from "./src/components/FooterMenu";
import ThemeToggle, { ThemeRoot } from "./src/components/ThemeToggle";
import { Text } from "./src/components/ui/text";
import BackOfficeScreen from "./src/screens/BackOfficeScreen";

const Stack = createNativeStackNavigator();
const Drawer = createDrawerNavigator();
// The footer menu is drawn outside the screens; this is how it moves between them.
const navigationRef = createNavigationContainerRef();

// The logo beside a screen's title. `children` is the title text.
function LogoTitle({ children, tintColor }) {
  return (
    <View className="flex-row items-center gap-2">
      <View className="h-7.75 w-9  rounded-md overflow-hidden border border-border bg-background shadow-sm shadow-black/5">
        <Image
          source={require("./src/public/hermes_logo.webp")}
          style={LOGO_SIZE}
          // contentFit="cover"
          contentFit="cover"
          accessibilityLabel="Hermes logo"
          className="py-10"
        />
      </View>
      <Text
        className="flex-1 text-center text-lg font-semibold"
        style={tintColor && { color: tintColor }}
      >
        {children}
      </Text>
    </View>
  );
}

function DrawerMenu(props) {
  const { signOut } = useAuth();
  return (
    <DrawerContentScrollView {...props}>
      <DrawerItemList {...props} />
      <DrawerItem
        label="Sign out"
        inactiveTintColor="#ef4444"
        onPress={() => signOut()}
      />
    </DrawerContentScrollView>
  );
}

// A sideways swipe on a drawer page goes to the page beside it in the footer menu: finger to
// the left, the next one; to the right, the one before. Before Home there is the drawer, which
// comes in from the left, so that swipe on Home opens it. A swipe from the very edge is the
// drawer's own, as before. It runs inside the drawer, whose view gesture-handler needs as root.
// A page with swipeEnabled: false in its options has neither swipe.
function SwipePages({ children, route, navigation, options }) {
  const swipe = Gesture.Pan()
    .runOnJS(true)
    // Off on the web, as the drawer's swipe is: there a mouse drag selects text.
    .enabled(Platform.OS !== "web" && options.swipeEnabled !== false)
    // Sideways only: a move that starts up or down is left to the page's scrolling.
    .activeOffsetX([-30, 30])
    .failOffsetY([-15, 15])
    .onEnd(({ translationX }, success) => {
      if (success) {
        goToPageBeside(navigation, route.name, translationX < 0 ? 1 : -1);
      }
    });
  return (
    <GestureDetector gesture={swipe}>
      <View className="flex-1">{children}</View>
    </GestureDetector>
  );
}

// The signed-in pages, behind the drawer that the header's three-line button opens. The app
// opens on Notifications: it is that screen that signs the phone up for pushes and opens a
// tapped banner's message. The footer menu goes to the pages by these names.
function MainDrawer() {
  const colorScheme = useSelector((state) => state.colorScheme);
  return (
    <Drawer.Navigator
      initialRouteName="Notifications"
      backBehavior="initialRoute"
      drawerContent={(props) => <DrawerMenu {...props} />}
      screenLayout={(props) => <SwipePages {...props} />}
      screenOptions={{
        headerTitle: (props) => <LogoTitle {...props} />,
        // The theme's foreground.
        drawerActiveTintColor: colorScheme === "dark" ? "#fafafa" : "#0a0a0a",
      }}
    >
      <Drawer.Screen
        name="Home"
        component={HomeScreen}
        options={{ drawerLabel: "Home", title: "Welcome" }}
      />
      <Drawer.Screen name="Notifications" component={NotificationScreen} />
      {/* Off here: this swipe would take the finger from a table that scrolls sideways in the web
          page. BackOfficeScreen.js has its own, which leaves those alone. */}
      <Drawer.Screen
        name="Back Office"
        component={BackOfficeScreen}
        options={{ swipeEnabled: false }}
      />
      <Drawer.Screen name="Settings" component={SettingsScreen} />
    </Drawer.Navigator>
  );
}

// Signed out, the only screens are Login and its code step; signing in or out swaps the screens.
function Screens() {
  const { isLoaded, isSignedIn } = useAuth();
  // Light or dark, as the button from ThemeToggle.js sets it: headers and the drawer follow it.
  const colorScheme = useSelector((state) => state.colorScheme);
  // The name of the screen that shows, which the footer menu marks.
  const [routeName, setRouteName] = React.useState();
  // The footer is drawn over the navigator, so it would cover an open drawer.
  const [drawerOpen, setDrawerOpen] = React.useState(false);
  const trackRoute = () => {
    setRouteName(navigationRef.getCurrentRoute()?.name);
    const root = navigationRef.getRootState();
    const inner = root?.routes[root.index]?.state;
    setDrawerOpen(
      inner?.type === "drawer" && getDrawerStatusFromState(inner) === "open",
    );
  };
  // The face of a message's body: font-message in tailwind.config.js.
  const [fontLoaded, fontError] = useFonts({ Fraunces_500Medium });
  // The account in the store follows the session: put back from the phone's storage when
  // Clerk restores a session, and cleared when there is none.
  React.useEffect(() => {
    if (!isLoaded) {
      return;
    }
    if (isSignedIn) {
      loadAccount().catch(console.warn);
    } else {
      store.dispatch(setAccount(null));
      forgetUser().catch(console.warn);
    }
  }, [isLoaded, isSignedIn]);
  if (!isLoaded || (!fontLoaded && !fontError)) {
    // Clerk is still reading the saved session; that needs the internet, not only the server.
    // The font comes with the app. Text drawn before it is loaded would keep the phone's own
    // font, so the screens wait for it; if it cannot be loaded they show in that font.
    return (
      <ActivityIndicator className="flex-1" accessibilityLabel="Loading" />
    );
  }
  return (
    // The footer menu reads the safe area, and is outside the navigator that provides one.
    // initialMetrics: without it the first frame is blank, while the phone is asked.
    <SafeAreaProvider initialMetrics={initialWindowMetrics}>
      <NavigationContainer
        ref={navigationRef}
        theme={colorScheme === "dark" ? DarkTheme : DefaultTheme}
        onReady={trackRoute}
        onStateChange={trackRoute}
      >
        <Stack.Navigator>
          {isSignedIn ? (
            <>
              {/* title: what an iPhone writes on the back button of Details. */}
              <Stack.Screen
                name="Main"
                component={MainDrawer}
                options={{ headerShown: false, title: "Back" }}
              />
              {/* <Stack.Screen name="Back Office" component={BackOfficeScreen} /> */}
              <Stack.Screen name="Details" component={DetailsScreen} />
            </>
          ) : (
            // Both pages show their own heading. Otp keeps a bare header for its back arrow.
            <>
              <Stack.Screen
                name="Login"
                component={LoginScreen}
                options={{ title: "Sign in", headerShown: false }}
              />
              <Stack.Screen
                name="Otp"
                component={OtpScreen}
                options={{
                  title: "Enter code",
                  headerTitle: "",
                  headerShadowVisible: false,
                }}
              />
            </>
          )}
        </Stack.Navigator>
      </NavigationContainer>
      {isSignedIn && !drawerOpen ? (
        <FooterMenu navigation={navigationRef} current={routeName} />
      ) : null}
      <ThemeToggle raised={isSignedIn && !drawerOpen} />
    </SafeAreaProvider>
  );
}

export default function App() {
  return (
    // The store holds who is signed in and light or dark mode (src/store.js).
    // tokenCache keeps the session in the phone's secure storage, so a restart stays signed in.
    // GestureHandlerRootView: the footer menu's drag is outside the drawer, which has its own.
    <GestureHandlerRootView>
      <Provider store={store}>
        <ThemeRoot>
          <ClerkProvider
            publishableKey={CLERK_PUBLISHABLE_KEY}
            tokenCache={tokenCache}
          >
            <Screens />
            {/* Where a phone draws an open Dialog (src/components/ui/dialog.js), over every screen. */}
            <PortalHost />
          </ClerkProvider>
        </ThemeRoot>
      </Provider>
    </GestureHandlerRootView>
  );
}

// expo-image takes no className. The logo is 1579x1326, so a little wider than tall.
const LOGO_SIZE = { width: 34, height: 28 };
