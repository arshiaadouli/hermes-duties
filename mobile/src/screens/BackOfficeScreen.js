import { SafeAreaView } from "react-native-safe-area-context";
// import { Text } from "../components/ui/text";
import React from "react";
import { StyleSheet } from "react-native";
import { WebView } from "react-native-webview";
import {
  goToPageBeside,
  hideFooterWhileScrolling,
} from "../components/FooterMenu";

// Runs in the web page: only there is it known what is under the finger. Tells the app of a
// sideways swipe ("next" or "previous"), unless what was touched moves sideways itself.
const REPORT_SWIPES = `
(function () {
  var options = { capture: true, passive: true };
  var start = null;

  function movesSideways(element) {
    for (var el = element; el; el = el.parentElement) {
      var style = getComputedStyle(el);
      if (
        // Wider inside than outside, such as a table. 1: the two are rounded.
        (el.scrollWidth > el.clientWidth + 1 &&
          /auto|scroll/.test(style.overflowX)) ||
        // The page handles sideways moves here with its own code, such as a carousel.
        /^(none|pan-y)$/.test(style.touchAction) ||
        el.type === "range"
      ) {
        return true;
      }
    }
    return false;
  }

  addEventListener("touchstart", function (event) {
    var touch = event.touches[0];
    // Two fingers zoom.
    start = event.touches.length === 1
      ? { x: touch.clientX, y: touch.clientY, left: visualViewport.pageLeft }
      : null;
  }, options);

  addEventListener("touchend", function (event) {
    if (!start) return;
    var touch = event.changedTouches[0];
    var x = touch.clientX - start.x;
    var y = touch.clientY - start.y;
    // As far and as level as the swipe of the other pages (App.js).
    var swiped = Math.abs(x) > 30 && Math.abs(x) > 2 * Math.abs(y);
    // The whole page moved sideways: it is zoomed in, or wider than the phone.
    var panned = visualViewport.pageLeft !== start.left;
    start = null;
    if (swiped && !panned && !movesSideways(event.target)) {
      window.ReactNativeWebView.postMessage(x < 0 ? "next" : "previous");
    }
  }, options);
})();
true;
`;

// A placeholder: what Home shows is still to be decided. The messages that were here are in
// NotificationScreen.js, which is also the screen the app opens on (see App.js for why).
export default function BackOfficeScreen({ navigation, route }) {
  function onMessage({ nativeEvent: { data } }) {
    if (data === "next" || data === "previous") {
      goToPageBeside(navigation, route.name, data === "next" ? 1 : -1);
    }
  }
  return (
    // No top edge: the header is already below the status bar, and its room would be left blank under it.
    <SafeAreaView
      style={styles.container}
      edges={["left", "right", "bottom"]}
    >
      <WebView
        source={{ uri: "https://fuelzone.com.au/bosfz/1" }}
        onScroll={hideFooterWhileScrolling}
        injectedJavaScript={REPORT_SWIPES}
        onMessage={onMessage}
        style={styles.container}
      />
    </SafeAreaView>
  );
}
const styles = StyleSheet.create({
  container: { flex: 1 },
});
