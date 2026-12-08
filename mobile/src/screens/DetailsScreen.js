import { ScrollView, Text, StyleSheet } from 'react-native';
import { useEffect, useState } from 'react';
import { Image } from 'expo-image';
import { convertToLocalTime } from '../utils';

// The pictures are fetched when this screen opens, not when the push arrives.
// expo-image keeps them on disk (cachePolicy "disk"), so opening the same message
// again, even offline, shows them without another download. A picture never
// changes, so a cached copy is never stale.
export default function DetailsScreen({ route }) {
  const { message } = route.params;
  const images = message.images;
  // The link that failed to load (offline, or the server deleted old pictures).
  const [failedUrl, setFailedUrl] = useState(null);

  useEffect(() => {
    console.log('DetailsScreen mounted with message:', message);
  }, [message]);

  const detailFailed = images?.detail && failedUrl === images.detail;

  return (
    <ScrollView style={styles.scroll} contentContainerStyle={styles.container}>
      <Text style={styles.time}>{convertToLocalTime(message.createdAt)}</Text>
      <Text style={styles.title}>{message.title}</Text>
      <Text style={styles.body}>{message.body}</Text>
      {images?.detail ? (
        detailFailed ? (
          <Text style={styles.missing}>The picture isn't available right now.</Text>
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
        )
      ) : null}
      {images?.plate ? (
        <Image
          source={{ uri: images.plate }}
          style={styles.plate}
          contentFit="contain"
          contentPosition="left"
          cachePolicy="disk"
          accessibilityLabel="Number plate"
        />
      ) : null}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  scroll: { flex: 1, backgroundColor: '#fff' },
  container: { padding: 20 },
  title: { fontSize: 28, fontWeight: '700' },
  body: { fontSize: 20, fontWeight: '400', marginTop: 10 },
  time: { fontSize: 14, fontWeight: '300' },
  photo: { width: '100%', aspectRatio: 16 / 9, marginTop: 16, borderRadius: 8, backgroundColor: '#f2f4f7' },
  plate: { width: '100%', height: 90, marginTop: 12 },
  missing: { marginTop: 16, color: '#888' },
});
