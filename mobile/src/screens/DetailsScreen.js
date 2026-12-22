import { ScrollView, StyleSheet, View } from "react-native";
import { useState } from "react";
import { Image } from "expo-image";
import MaterialIcons from "@expo/vector-icons/MaterialIcons";
import { cssInterop } from "nativewind";
import { Card } from "../components/ui/card";
import { Text } from "../components/ui/text";
import { hideFooterWhileScrolling } from "../components/FooterMenu";
import { convertToLocalTime } from "../utils";
import TypeWriterEffect from "react-native-typewriter-effect";
// The theme's muted-foreground: the icon font takes no className.
const MUTED = "#737373";

cssInterop(TypeWriterEffect, { className: "style" });

// One part of the message, in a card under a small heading.
function LabelledCard({ icon, label, children }) {
  return (
    <Card className="gap-3 p-4">
      <View className="flex-row items-center gap-1.5">
        <MaterialIcons name={icon} size={14} color={MUTED} />
        <Text className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
          {label}
        </Text>
      </View>
      {children}
    </Card>
  );
}

// The pictures are fetched when this screen opens, not when the push arrives.
// expo-image keeps them on disk (cachePolicy "disk"), so opening the same message
// again, even offline, shows them without another download. A picture never
// changes, so a cached copy is never stale.
export default function DetailsScreen({ route }) {
  const { message } = route.params;
  const images = message.images;
  // The link that failed to load (offline, or the server deleted old pictures).
  const [failedUrl, setFailedUrl] = useState(null);

  const detailFailed = images?.detail && failedUrl === images.detail;

  return (
    // pb-36: room under the last card for the footer menu, which floats over the screen.
    <ScrollView
      className="flex-1 bg-background"
      contentContainerClassName="gap-4 p-4 pb-36"
      onScroll={hideFooterWhileScrolling}
    >
      <View className="gap-2 px-1 pt-1">
        <Text
          className="text-3xl font-bold tracking-tight"
          role="heading"
          aria-level="1"
        >
          {message.title}
        </Text>
        <View className="flex-row items-center gap-1.5">
          <MaterialIcons name="schedule" size={14} color={MUTED} />
          <Text variant="muted">{convertToLocalTime(message.createdAt)}</Text>
        </View>
      </View>
      {message.body ? (
        <LabelledCard icon="notes" label="Message">
          {/* Set as a quote: in the message face (font-message, tailwind.config.js), with a rule down its left. */}
          <View className="border-l-2 border-primary pl-3.5">
            <TypeWriterEffect
              className="font-message text-xl leading-8 text-foreground/90"
              content={message.body}
              maxDelay={1}
            />
          </View>
        </LabelledCard>
      ) : null}
      {images?.detail ? (
        <LabelledCard icon="photo-camera" label="Camera">
          {detailFailed ? (
            <Text variant="muted">The picture isn't available right now.</Text>
          ) : (
            <Image
              source={{ uri: images.detail }}
              style={styles.photo}
              contentFit="contain"
              cachePolicy="disk"
              transition={200}
              accessibilityLabel="Camera picture of the event"
              onError={() => setFailedUrl(images.detail)}
            />
          )}
        </LabelledCard>
      ) : null}
      {images?.plate ? (
        <LabelledCard icon="directions-car" label="Number plate">
          <Image
            source={{ uri: images.plate }}
            style={styles.plate}
            contentFit="contain"
            contentPosition="left"
            cachePolicy="disk"
            accessibilityLabel="Number plate"
          />
        </LabelledCard>
      ) : null}
    </ScrollView>
  );
}

// expo-image takes no className, so the pictures keep plain styles.
const styles = StyleSheet.create({
  photo: {
    width: "100%",
    aspectRatio: 16 / 9,
    borderRadius: 8,
    backgroundColor: "#f2f4f7",
  },
  plate: { width: "100%", height: 90 },
});
