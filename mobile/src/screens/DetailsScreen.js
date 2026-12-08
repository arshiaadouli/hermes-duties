import { View, Text, StyleSheet } from 'react-native';
import { useEffect } from 'react';
import { convertToLocalTime } from '../utils';
export default function DetailsScreen({ route }) {
  const { message } = route.params;
  useEffect(() => {
    console.log('DetailsScreen mounted with message:', message);
  }, [message]);

  return (
    <View style={styles.container}>
      <Text style={styles.time}>{convertToLocalTime(message.createdAt)}</Text>
      <Text style={styles.title}>{message.title}</Text>
      <Text style={styles.body}>{message.body}</Text>
      {/* <Text style={styles.price}>${message.price}</Text> */}
      {/* <Text style={styles.description}>{message.description}</Text> */}
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, padding: 20, backgroundColor: '#fff' },
  title: { fontSize: 28, fontWeight: '700'},
  body: { fontSize: 20, fontWeight: '400', marginTop: 10 },
  time: { fontSize: 14, fontWeight: '300' },
});
