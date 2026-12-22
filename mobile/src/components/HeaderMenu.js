import React, { useState, useEffect } from "react";
import { Modal, Pressable, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { useAuth } from "@clerk/expo";
import { Button } from "./ui/button";
import { Text } from "./ui/text";

// The hamburger button in the header of every signed-in screen, and the menu it opens:
// links to Home, Notifications and Settings, and Sign out. `navigation` comes from the
// screen the header belongs to.
export default function HeaderMenu({ navigation }) {
  const [open, setOpen] = useState(false);
  const { signOut } = useAuth();
  const { top } = useSafeAreaInsets();

  // Close first: signing out removes this header, and the menu must not outlive it.
  const pick = (action) => () => {
    setOpen(false);
    action();
  };

  return (
    <>
      {/* Three bars drawn as views: a "☰" character is missing from some phones' fonts. */}
      <Button
        variant="ghost"
        size="icon"
        className="mr-3 flex-col gap-1"
        onPress={() => setOpen(true)}
        hitSlop={8}
        accessibilityLabel="Menu"
      >
        <View className="h-0.5 w-[22px] rounded-full bg-foreground" />
        <View className="h-0.5 w-[22px] rounded-full bg-foreground" />
        <View className="h-0.5 w-[22px] rounded-full bg-foreground" />
      </Button>

      <Modal
        visible={open}
        transparent
        animationType="fade"
        onRequestClose={() => setOpen(false)}
      >
        {/* A press anywhere outside the menu closes it. */}
        <Pressable
          className="flex-1 items-end bg-black/20"
          onPress={() => setOpen(false)}
          accessibilityLabel="Close menu"
        >
          <View
            className="mr-2 min-w-[180px] rounded-md border border-border bg-popover p-1 shadow-md shadow-black/10"
            style={{ marginTop: top + HEADER_HEIGHT }}
          >
            {/* popTo: back to the Home already open, where navigate would stack a second one. */}
            <Button
              variant="ghost"
              className="justify-start"
              role="link"
              onPress={pick(() => navigation.popTo("Home"))}
            >
              <Text>Home</Text>
            </Button>
            <Button
              variant="ghost"
              className="justify-start"
              role="link"
              onPress={pick(() => navigation.popTo("Notifications"))}
            >
              <Text>Notifications</Text>
            </Button>
            <Button
              variant="ghost"
              className="justify-start"
              role="link"
              onPress={pick(() => navigation.popTo("Settings"))}
            >
              <Text>Settings</Text>
            </Button>

            <View className="my-1 h-px bg-border" />
            <Button
              variant="ghost"
              className="justify-start"
              onPress={pick(() => signOut())}
            >
              <Text className="text-destructive">Sign out</Text>
            </Button>
          </View>
        </Pressable>
      </Modal>
    </>
  );
}

// Roughly where the header ends on every platform (44 on iPhone, 56-64 elsewhere), so the
// menu opens just under the button.
const HEADER_HEIGHT = 52;
