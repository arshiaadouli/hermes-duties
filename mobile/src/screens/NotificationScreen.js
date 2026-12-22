import React, {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import {
  ActivityIndicator,
  AppState,
  BackHandler,
  FlatList,
  Platform,
  StyleSheet,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { Drawer } from "react-native-drawer-layout";
import MaterialIcons from "@expo/vector-icons/MaterialIcons";
import * as Notifications from "expo-notifications";
import { useSelector } from "react-redux";
import {
  fetchNotificationMessages,
  listNotifications,
  PAGE_SIZE,
  searchNotificationMessagesByKeyword,
  isNotificationInApplication,
} from "../api";
import { API_KEY, SERVER_URL } from "../config";
import { getDeviceId } from "../deviceId";
import {
  handleActionResponse,
  setupNotifications,
  showActionBannerWhileOpen,
} from "../notifications";
import { startRegistration } from "../registration";
import {
  getWebPermission,
  requestWebPermission,
  showWebNotification,
} from "../webNotifications";
import { convertToLocalTime } from "../utils";
import { Image } from "expo-image";
import ContextMenu from "../ContextMenu";
import { Button } from "../components/ui/button";
import { SearchInput } from "../components/SearchBar";
import { hideFooterWhileScrolling } from "../components/FooterMenu";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "../components/ui/card";
import { Section } from "../screens/settings/shared";
import { Text } from "../components/ui/text";
import { cn } from "../lib/utils";
import ApplicationSelectForm from "../components/ApplicationSelectForm";
import { getItem, setItem } from "../../src/localStorage";

const STATUS_TEXT = {
  starting: "Starting…",
  on: "Notifications on",
  off: "Notifications are off. Allow them in Settings",
  "expo-go": "Push needs the installed app, not Expo Go",
  error: "Couldn't turn on notifications. Reopen the app to try again",
  offline: "Can't reach the server, retrying…",
  unconfigured: "No server set",
  "web-off": "Notifications are off",
  "web-blocked":
    "Notifications are blocked. Allow them in the browser’s site settings",
  "web-unsupported": "This browser has no notifications",
};

// The theme's foreground, light and dark: the icon font takes no className.
const FOREGROUND = { light: "#0a0a0a", dark: "#fafafa" };

const toItem = (m) => ({
  id: m.id,
  title: m.title || "Message",
  body: m.body ?? "",
  short_body: m.short_body ?? null,
  // The notification the message is about; null when it was sent without one.
  notificationId: m.notification_id ?? null,
  createdAt: Date.parse(m.created_at),
  // Links to the event's pictures ({ banner, detail, plate }); null for a text-only message.
  images: m.images ?? null,
});

// The id the server put in a push, from a tapped banner.
const tappedMessageId = (response) => {
  const request = response?.notification?.request;
  return (
    request?.content?.data?.message_id ??
    request?.trigger?.remoteMessage?.data?.message_id ??
    null
  );
};

function compareMessages(a, b) {
  return b.createdAt - a.createdAt || (a.id < b.id ? 1 : -1);
}

function toNotificationItems(groups) {
  return Object.fromEntries(
    Object.entries(groups).map(([notificationId, messages]) => [
      notificationId,
      messages.map(toItem).sort(compareMessages),
    ]),
  );
}

function flattenNotificationMessages(groups) {
  return Object.values(groups).flat();
}

function oldestNotificationMessage(groups) {
  return flattenNotificationMessages(groups).reduce(
    (oldest, message) =>
      !oldest || compareMessages(oldest, message) < 0 ? message : oldest,
    null,
  );
}

function mergeNotificationMessages(current, incoming) {
  const merged = {};
  for (const [notificationId, messages] of [
    ...Object.entries(current),
    ...Object.entries(incoming),
  ]) {
    const byId = new Map(
      (merged[notificationId] ?? []).map((message) => [message.id, message]),
    );
    for (const message of messages) {
      byId.set(message.id, message);
    }
    merged[notificationId] = [...byId.values()].sort(compareMessages);
  }
  return merged;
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

export default function NotificationScreen({ navigation }) {
  const [selectedApplication, setSelectedApplication] = useState(null);
  const [deviceId, setDeviceId] = useState("");
  // Who is signed in: the server lists and pushes only the notifications they are a user of.
  const userId = useSelector((state) => state.account?.id);
  const currentUserIdRef = useRef(userId);
  currentUserIdRef.current = userId;
  const [status, setStatus] = useState(
    SERVER_URL ? "starting" : "unconfigured",
  );
  const [notificationNames, setNotificationNames] = useState({});
  const [notificationMessages, setNotificationMessages] = useState({});
  const notificationMessagesRef = useRef({});
  const [refreshing, setRefreshing] = useState(false);
  const deviceIdRef = useRef("");
  const seenRef = useRef(null); // ids already listed; null until the first load
  const [webPermission, setWebPermission] = useState(getWebPermission());
  const [searchedKeyword, setSearchedKeyword] = useState("");
  // What the search found; null while the search box is empty.
  const [found, setFound] = useState(null);
  // Counts the searches answered. A page that comes back after the next one is dropped.
  const searchRef = useRef(0);
  // The last notification message and of `found`, once the server said there is nothing
  // older: a page came back short.
  const [listEndId, setListEndId] = useState(null);
  const [foundEndId, setFoundEndId] = useState(null);
  const [loadingMore, setLoadingMore] = useState(false);
  // The side panel inside this page, opened by the header's right-hand button.
  const [panelOpen, setPanelOpen] = useState(false);
  const colorScheme = useSelector((state) => state.colorScheme);
  // While the panel is open, a sideways swipe closes it rather than changing pages or opening
  // the menu (SwipePages in App.js). undefined puts back the drawer's default, off on the web.
  useLayoutEffect(() => {
    navigation.setOptions({
      swipeEnabled: panelOpen ? false : undefined,
      headerRight: () => (
        <Button
          variant="ghost"
          size="icon"
          className="mr-3"
          onPress={() => setPanelOpen(true)}
          accessibilityLabel="Open panel"
        >
          <MaterialIcons
            name="view-sidebar"
            size={22}
            color={FOREGROUND[colorScheme]}
          />
        </Button>
      ),
    });
  }, [navigation, panelOpen, colorScheme]);
  // Android's back button closes the panel instead of leaving the app.
  useEffect(() => {
    if (!panelOpen) {
      return;
    }
    const sub = BackHandler.addEventListener("hardwareBackPress", () => {
      setPanelOpen(false);
      return true;
    });
    return () => sub.remove();
  }, [panelOpen]);

  useEffect(() => {
    let active = true;
    listNotifications()
      .then((notifications) => {
        if (active) {
          setNotificationNames(
            Object.fromEntries(notifications.map(({ id, name }) => [id, name])),
          );
        }
      })
      .catch((error) =>
        console.warn("Could not load notification names:", error),
      );
    return () => {
      active = false;
    };
  }, []);

  // Messages arrive as pushes; the list itself always comes from the server.
  // Returns the server's list, or null when it could not be loaded.
  const loadHistory = useCallback(async () => {
    const id = deviceIdRef.current;
    if (!id || !SERVER_URL) {
      return null;
    }

    try {
      const groups = await fetchNotificationMessages(id, undefined, userId);
      if (currentUserIdRef.current !== userId) {
        return null;
      }
      const list = Object.values(groups).flat();
      const incoming = toNotificationItems(groups);
      // Browser banner for messages that turned up since the last load (the
      // first load only records what is already there).
      if (Platform.OS === "web") {
        const seen = seenRef.current;
        seenRef.current = new Set([...(seen ?? []), ...list.map((m) => m.id)]);
        if (seen) {
          list
            .filter((m) => !seen.has(m.id))
            .reverse()
            .forEach((m) => showWebNotification(toItem(m)));
        }
      }
      // If more than a page arrived while away, start from the new page instead of
      // showing a list with a gap between it and the older messages already loaded.
      const currentIds = new Set(
        flattenNotificationMessages(notificationMessagesRef.current).map(
          (message) => message.id,
        ),
      );
      const gap =
        list.length === PAGE_SIZE &&
        !list.some((message) => currentIds.has(message.id));
      const next = mergeNotificationMessages(
        gap ? {} : notificationMessagesRef.current,
        incoming,
      );
      notificationMessagesRef.current = next;
      setNotificationMessages(next);
      if (list.length < PAGE_SIZE) {
        setListEndId(oldestNotificationMessage(incoming)?.id ?? null);
      } else if (gap) {
        setListEndId(null);
      }
      return list;
    } catch (e) {
      console.warn(e);
      return null;
    }
  }, [userId]);
  // A list loaded for whoever was signed in before, or before the app knew who is, is not this user's.
  useEffect(() => {
    notificationMessagesRef.current = {};
    setNotificationMessages({});
    setListEndId(null);
    setFound(null);
    setFoundEndId(null);
    seenRef.current = null;
    searchRef.current += 1;
  }, [userId]);

  // A banner was tapped: show the message it was about, with its pictures.
  // A press on one of its buttons (Accept / Decline) is handled instead, and opens nothing.
  const openTappedMessage = useCallback(
    async (response) => {
      const messageId = tappedMessageId(response);
      Notifications.clearLastNotificationResponse(); // so this tap is not handled twice
      if (handleActionResponse(response, messageId)) {
        return;
      }
      const list = await loadHistory();
      const message = messageId && list?.find((m) => m.id === messageId);
      if (message) {
        navigation.navigate("Details", { message: toItem(message) });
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
      if (Platform.OS !== "web") {
        const launchedBy = Notifications.getLastNotificationResponse();
        if (launchedBy) {
          openTappedMessage(launchedBy);
        }
      }
      // Registers now and after every token change; loads the list each time.
      registration = startRegistration(id, {
        userId,
        onStatus: setStatus,
        onRegistered: loadHistory,
      });
    })().catch(console.warn);

    // Back in the foreground: register again (permission may have been turned
    // on in Settings meanwhile), which also reloads the list.
    const appStateSub = AppState.addEventListener("change", (state) => {
      if (state === "active") {
        registration?.refresh();
      }
    });
    // A push arrived while the app is open, or a banner was tapped.
    // Browsers get no pushes; poll the list instead.
    const isWeb = Platform.OS === "web";
    const pushSubs = isWeb
      ? []
      : [
          Notifications.addNotificationReceivedListener((notification) => {
            loadHistory();
            showActionBannerWhileOpen(notification).catch(console.warn);
          }),
          Notifications.addNotificationResponseReceivedListener(
            openTappedMessage,
          ),
        ];
    const poll = isWeb ? setInterval(loadHistory, 5000) : null;

    return () => {
      unmounted = true;
      appStateSub.remove();
      pushSubs.forEach((sub) => sub.remove());
      registration?.stop();
      clearInterval(poll); // does nothing when there is no poll
    };
  }, [loadHistory, openTappedMessage, userId]);

  const onRefresh = useCallback(async () => {
    setRefreshing(true);
    try {
      await loadHistory();
    } finally {
      setRefreshing(false);
    }
  }, [loadHistory]);

  const onEnableWeb = useCallback(async () => {
    setWebPermission(await requestWebPermission());
  }, []);

  let shownStatus = status;
  if (Platform.OS === "web" && SERVER_URL) {
    shownStatus =
      webPermission === "granted"
        ? "on"
        : webPermission === "default"
          ? "web-off"
          : `web-${webPermission}`;
  }
  const onView = useCallback(
    (item) => {
      navigation.navigate("Details", { message: item });
    },
    [navigation],
  );
  const shown = found ?? notificationMessages;
  const last = oldestNotificationMessage(shown);
  const ended = !last || last.id === (found ? foundEndId : listEndId);
  useEffect(() => {
    const checkSelectedApplication = async () => {
      if (selectedApplication === null) {
        const applicationId = await getItem("selectedApplication");
        setSelectedApplication(applicationId);
      }
    };
    checkSelectedApplication();
  }, [selectedApplication]);

  const notificationSections = Object.entries(shown)
    .filter(([, list]) => list.length)
    .filter(async ([notificationId]) =>
      selectedApplication
        ? await isNotificationInApplication(notificationId, selectedApplication)
        : true,
    )
    .map(([notificationId, list]) => ({
      notificationId,
      title: notificationNames[notificationId] ?? notificationId,
      messages: list,
    }))

    .sort((a, b) => compareMessages(a.messages[0], b.messages[0]));
  // The next page of the list on screen: the messages older than its last one. The list
  // asks when it is scrolled to its end, and so does the button under it.
  const loadMore = async () => {
    if (ended || loadingMore) {
      return;
    }
    const search = searchRef.current;
    setLoadingMore(true);
    try {
      const groups = found
        ? await searchNotificationMessagesByKeyword(
            searchedKeyword.trim(),
            API_KEY,
            last.id,
            userId,
          )
        : await fetchNotificationMessages(deviceIdRef.current, last.id, userId);
      // A page of a search is dropped when another search was answered meanwhile.
      if (
        currentUserIdRef.current === userId &&
        (!found || search === searchRef.current)
      ) {
        const incoming = toNotificationItems(groups);
        const page = flattenNotificationMessages(incoming);
        if (found) {
          setFound((current) =>
            mergeNotificationMessages(current ?? {}, incoming),
          );
        } else {
          const next = mergeNotificationMessages(
            notificationMessagesRef.current,
            incoming,
          );
          notificationMessagesRef.current = next;
          setNotificationMessages(next);
        }
        if (page.length < PAGE_SIZE) {
          const oldest = oldestNotificationMessage(incoming);
          (found ? setFoundEndId : setListEndId)(oldest?.id ?? last.id);
        }
      }
    } catch (e) {
      console.warn(e);
    } finally {
      setLoadingMore(false);
    }
  };
  // The stack header already sits below the status bar, so no top inset here.
  return (
    <SafeAreaView
      className="flex-1 bg-background"
      edges={["left", "right", "bottom"]}
    >
      <Drawer
        open={panelOpen}
        onOpen={() => setPanelOpen(true)}
        onClose={() => setPanelOpen(false)}
        drawerPosition="right"
        swipeEnabled={panelOpen}
        overlayAccessibilityLabel="Close panel"
        renderDrawerContent={() => (
          <View className="flex-1 border-l border-border bg-background p-4">
            <Button
              variant="ghost"
              size="icon"
              className="self-end"
              onPress={() => setPanelOpen(false)}
              accessibilityLabel="Close panel"
            >
              <MaterialIcons
                name="close"
                size={22}
                color={FOREGROUND[colorScheme]}
              />
            </Button>
            <View>
              <Text variant="h4" className="mb-2">
                Applications
              </Text>
              <View className="h-px self-stretch bg-gray-300 my-3" />
            </View>
            <View className="flex-1">
              <ApplicationSelectForm
                selected={selectedApplication}
                setSelected={setSelectedApplication}
              />
            </View>
            {/* The panel's content goes here. */}
          </View>
        )}
      >
        <View className="flex-1 p-4">
          <View className="mb-2 flex-row items-center">
            <View
              className={cn(
                "mr-2 size-2.5 rounded-full",
                shownStatus === "on" ? "bg-green-600" : "bg-amber-500",
              )}
            />
            <Text variant="h4" className="shrink">
              {STATUS_TEXT[shownStatus]}
            </Text>
          </View>
          {Platform.OS === "web" && webPermission === "default" ? (
            <Button className="mb-2 self-start" onPress={onEnableWeb}>
              <Text>Turn on notifications</Text>
            </Button>
          ) : null}
          <Text
            variant="muted"
            className="mb-0.5 text-xs"
            selectable
            numberOfLines={1}
          >
            Device ID: {deviceId || "loading…"}
          </Text>
          <Text
            variant="muted"
            className="mb-4 text-xs"
            selectable
            numberOfLines={2}
          >
            {SERVER_URL
              ? `Server: ${SERVER_URL}`
              : "Set SERVER_URL in src/config.js, or start the app with npx expo start."}
          </Text>
          <SearchInput
            searchedKeyword={searchedKeyword}
            setSearchedKeyword={setSearchedKeyword}
            onResults={(groups) => {
              searchRef.current += 1;
              const results = groups && toNotificationItems(groups);
              setFound(results);
              // A short first page is the whole answer.
              const list = results ? flattenNotificationMessages(results) : [];
              setFoundEndId(
                results && list.length < PAGE_SIZE
                  ? (oldestNotificationMessage(results)?.id ?? null)
                  : null,
              );
            }}
          />
          <FlatList
            style={{ flex: 1 }}
            data={notificationSections}
            keyExtractor={(section) => section.notificationId}
            renderItem={({ item: section }) => (
              <>
                {selectedApplication &&
                !isNotificationInApplication(
                  section.notificationId,
                  selectedApplication,
                ) ? (
                  <></>
                ) : (
                  <View className="mb-3">
                    <Section title={section.title}>
                      <View className="gap-2 p-3">
                        {section.messages.map((message) => (
                          <Card key={message.id} className="gap-3 py-4">
                            <CardHeader className="px-4">
                              <CardTitle>{message.title}</CardTitle>
                              <CardDescription className="text-xs">
                                {convertToLocalTime(message.createdAt)}
                              </CardDescription>
                            </CardHeader>
                            <CardContent className="gap-2.5 px-4">
                              <Text className="font-message text-[15px] leading-6 text-foreground/80">
                                {message.short_body ? (
                                  <>
                                    {message.short_body}...{" "}
                                    <Text
                                      className="text-[15px] leading-6 underline"
                                      onPress={() => onView(message)}
                                    >
                                      View More
                                    </Text>
                                  </>
                                ) : (
                                  message.body
                                )}
                              </Text>
                              <CardPicture images={message.images} />
                            </CardContent>
                            <CardFooter className="justify-end px-4">
                              <Button size="sm" onPress={() => onView(message)}>
                                <Text>View Details</Text>
                              </Button>
                            </CardFooter>
                          </Card>
                        ))}
                      </View>
                    </Section>
                  </View>
                )}
              </>
            )}
            ListEmptyComponent={
              <Text className="py-8 text-center text-muted-foreground">
                {found
                  ? "No notification messages match."
                  : "No notification messages yet."}
              </Text>
            }
            ListFooterComponent={
              loadingMore ? (
                <View className="py-4">
                  <ActivityIndicator />
                </View>
              ) : null
            }
            contentContainerClassName="pb-20"
            onScroll={hideFooterWhileScrolling}
            keyboardShouldPersistTaps="handled"
            refreshing={refreshing}
            onRefresh={SERVER_URL ? onRefresh : undefined}
            onEndReached={loadMore}
            onEndReachedThreshold={0.4}
          />
        </View>
      </Drawer>
    </SafeAreaView>
  );
}

// expo-image takes no className, so the picture keeps a plain style.
const styles = StyleSheet.create({
  photo: {
    width: "100%",
    aspectRatio: 16 / 9,
    borderRadius: 8,
    backgroundColor: "#e3e6ea",
  },
});
