import { SafeAreaView } from "react-native-safe-area-context";
// import { Text } from "../components/ui/text";
import React from "react";
import { StyleSheet } from "react-native";
import { WebView } from "react-native-webview";
import { hideFooterWhileScrolling } from "../components/FooterMenu";
// A placeholder: what Home shows is still to be decided. The messages that were here are in
// NotificationScreen.js, which is also the screen the app opens on (see App.js for why).
export default function HomeScreen() {
  return (
    // No top edge: the header is already below the status bar, and its room would be left blank under it.
    <SafeAreaView
      style={styles.container}
      edges={["left", "right", "bottom"]}
    >
      <WebView
        source={{ uri: "http://192.168.15.218" }}
        onScroll={hideFooterWhileScrolling}
        style={styles.container}
      />
    </SafeAreaView>
  );
}
const styles = StyleSheet.create({
  container: { flex: 1 },
});
