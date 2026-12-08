import { SERVER_URL } from './config';

// Stored messages for this device, newest first: ones sent to every device
// plus ones sent to this device only.
export async function fetchMessages(deviceId, limit = 50) {
  const url = `${SERVER_URL}/messages?device_id=${encodeURIComponent(deviceId)}&limit=${limit}`;
  const res = await fetch(url);
  if (!res.ok) {
    throw new Error(`GET /messages failed with ${res.status}`);
  }
  return res.json();
}

// Tells the server how to reach this phone with pushes.
//   platform         'android' | 'ios'
//   pushToken        a token string; null when the phone has none (clears the
//                    server's copy); undefined to leave the server's copy alone
//   apnsEnvironment  'development' | 'production' | null (iPhone only)
// Throws when the server can't be reached or refuses.
export async function registerDevice(deviceId, { platform, pushToken, apnsEnvironment }) {
  const body = { platform, apns_environment: apnsEnvironment ?? null };
  if (pushToken !== undefined) {
    body.push_token = pushToken;
  }
  const res = await fetch(`${SERVER_URL}/devices/${encodeURIComponent(deviceId)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    throw new Error(`PUT /devices failed with ${res.status}`);
  }
}
