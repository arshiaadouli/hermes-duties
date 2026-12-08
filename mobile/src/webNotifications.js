// Browser notifications for the web build, shown while the page is open.
// (Pushes with the page closed would need a service worker and a web-push
// sender on the server.)

const supported = () => typeof window !== 'undefined' && 'Notification' in window;

// 'granted' | 'denied' | 'default' (not asked yet) | 'unsupported'
export function getWebPermission() {
  return supported() ? Notification.permission : 'unsupported';
}

// Must be called from a click: Safari and some Chrome settings ignore prompts
// that don't come from a user gesture.
export async function requestWebPermission() {
  if (!supported()) {
    return 'unsupported';
  }
  return Notification.requestPermission();
}

export function showWebNotification({ id, title, body }) {
  if (getWebPermission() !== 'granted') {
    return;
  }
  try {
    // `tag` makes a repeat of the same message replace the first banner.
    const n = new Notification(title, { body, tag: id });
    n.onclick = () => {
      window.focus();
      n.close();
    };
  } catch (e) {
    console.warn('Could not show a notification', e);
  }
}
