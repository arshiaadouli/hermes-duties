import { SERVER_URL } from "./config";

// How many messages the app asks for at a time. A page shorter than this is the last one.
export const PAGE_SIZE = 50;

async function fetchMessagePage(deviceId, before, userId) {
  const url = `${SERVER_URL}/messages?device_id=${encodeURIComponent(deviceId)}&limit=${PAGE_SIZE}${before ? `&before=${encodeURIComponent(before)}` : ""}${userId ? `&user_id=${encodeURIComponent(userId)}` : ""}`;
  const res = await fetch(url);
  if (!res.ok) {
    throw new Error(`GET /messages failed with ${res.status}`);
  }
  return res.json();
}

// Stored messages for this device, newest first: ones sent to every device
// plus ones sent to this device only. One page of them: the newest, or with `before`
// (a message's id) the ones older than that message.
// userId: who is signed in. Of those messages, the server then answers only the ones about a
// notification the user has a record for (listNotificationUsers), and the ones about no notification.
export async function fetchMessages(deviceId, before, userId) {
  return fetchMessagePage(deviceId, before, userId);
}

function groupNotificationMessages(messages) {
  return messages.reduce((groups, message) => {
    const notificationId = message.notification_id;
    if (notificationId) {
      (groups[notificationId] ??= []).push(message);
    }
    return groups;
  }, {});
}

async function collectNotificationMessages(fetchPage, before) {
  const messages = [];
  let cursor = before;
  while (messages.length < PAGE_SIZE) {
    const page = await fetchPage(cursor);
    messages.push(...page.filter((message) => message.notification_id));
    if (page.length < PAGE_SIZE) {
      break;
    }
    const nextCursor = page.at(-1)?.id;
    if (!nextCursor || nextCursor === cursor) {
      break;
    }
    cursor = nextCursor;
  }
  return messages.slice(0, PAGE_SIZE);
}

// Returns up to one page of notification-linked messages, skipping general messages while
// continuing to use the server's message-id cursor.
export async function fetchNotificationMessages(deviceId, before, userId) {
  const messages = await collectNotificationMessages(
    (cursor) => fetchMessagePage(deviceId, cursor, userId),
    before,
  );
  return groupNotificationMessages(messages);
}
// Tells the server how to reach this phone with pushes.
//   platform         'android' | 'ios'
//   pushToken        a token string; null when the phone has none (clears the
//                    server's copy); undefined to leave the server's copy alone
//   apnsEnvironment  'development' | 'production' | null (iPhone only)
//   userId           the id of the user signed in on the phone, whose notification_users records
//                    decide which pushes about a notification it gets; null when nobody is signed in;
//                    undefined to leave the server's copy alone
// Throws when the server can't be reached or refuses.
export async function registerDevice(
  deviceId,
  { platform, pushToken, apnsEnvironment, userId },
) {
  const body = { platform, apns_environment: apnsEnvironment ?? null };
  if (pushToken !== undefined) {
    body.push_token = pushToken;
  }
  if (userId !== undefined) {
    body.user_id = userId;
  }
  const res = await fetch(
    `${SERVER_URL}/devices/${encodeURIComponent(deviceId)}`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    },
  );
  if (!res.ok) {
    throw new Error(`PUT /devices failed with ${res.status}`);
  }
}

// One step of signing in. Returns the server's JSON answer. Throws an Error whose
// message can be shown to the user; `refused` is the message for a 401.
async function signInStep(path, body, refused) {
  const res = await fetch(`${SERVER_URL}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }).catch(() => {
    throw new Error("Can't reach the server");
  });
  if (res.status === 401) {
    throw new Error(refused);
  }
  if (!res.ok) {
    throw new Error(`Sign-in failed (server answered ${res.status})`);
  }
  return res.json();
}

// Has the server email a sign-in code to this address, if its users collection has it.
export async function login(email) {
  await signInStep("/login", { email }, "No account for that email");
}

// Has the server check the code it emailed. Returns { ticket, user }: the one-use Clerk
// sign-in ticket, and the server's record of the user with every group they are in under `groups`.
export function verifyCode(email, code) {
  return signInStep("/login/verify", { email, code }, "Wrong or expired code");
}

// ---- The server's other calls ----
//
// Each returns the server's JSON answer (null after a delete, which has none), and throws
// an Error that names the call, the HTTP status and the server's reason when it gave one.
//
// apiKey: when the server has an API_KEY set, every call below needs it, except getHealth
// and the ones that say they need none. The caller passes it: API_KEY in config.js, which anyone who has the app can read.
//
// Pictures need no call here: a message carries ready-made links to them (`images`).

// { groupId: 'x' } -> { group_id: 'x' }: the names the server uses.
const toServerNames = (fields) =>
  Object.fromEntries(
    Object.entries(fields).map(([name, value]) => [
      name.replace(/[A-Z]/g, (c) => `_${c.toLowerCase()}`),
      value,
    ]),
  );

async function call(method, path, { body, apiKey } = {}) {
  const headers = {};
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  if (apiKey) {
    headers["X-API-Key"] = apiKey;
  }
  const res = await fetch(`${SERVER_URL}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(toServerNames(body)),
  });
  if (!res.ok) {
    const detail = (await res.json().catch(() => null))?.detail;
    const reason =
      typeof detail === "string"
        ? detail
        : detail
          ? JSON.stringify(detail)
          : "";
    throw new Error(
      `${method} ${path} failed with ${res.status}${reason && `: ${reason}`}`,
    );
  }
  return res.status === 204 ? null : res.json();
}

const id = encodeURIComponent;

// { status: 'ok', fcm: true|false, apns: true|false }
export function getHealth() {
  return call("GET", "/health");
}

// message: { title, body, shortBody, deviceId, notificationId, actionable, imagePath }; only title is
// required. Leave out deviceId to send to every device. With notificationId the push goes only to
// the phones of users with a record for that notification (listNotificationUsers).
export function sendMessage(message, apiKey) {
  return call("POST", "/messages", { body: message, apiKey });
}

// One message, whoever it was sent to, as fetchMessages has them. Refused (404) when there is none with that id.
export function getMessage(messageId, apiKey) {
  return call("GET", `/messages/${id(messageId)}`, { apiKey });
}

// changes: { title, body, shortBody, notificationId }; whatever is left out keeps its value, and
// notificationId null takes the message off its notification. Nothing is pushed again.
export function updateMessage(messageId, changes, apiKey) {
  return call("PUT", `/messages/${id(messageId)}`, { body: changes, apiKey });
}

// Also removes its pictures. Refused (404) when there is no message with that id.
export function deleteMessage(messageId, apiKey) {
  return call("DELETE", `/messages/${id(messageId)}`, { apiKey });
}

// Every registered device, each with its whole `group` record (or null).
export function listDevices(apiKey) {
  return call("GET", "/devices", { apiKey });
}

// device: { id, platform, groupId, pushToken, apnsEnvironment }; the first three are
// required. Refused (409) when the id is already registered.
export function createDevice(device, apiKey) {
  return call("POST", "/devices", { body: device, apiKey });
}

// Moves an existing device to another group.
export function setDeviceGroup(deviceId, groupId, apiKey) {
  return call("PUT", `/devices/${id(deviceId)}/group`, {
    body: { groupId },
    apiKey,
  });
}

// Every group, by name, each with the ids of its notifications under `notificationIds`.
export function listGroups(apiKey) {
  return call("GET", "/groups", { apiKey });
}

// One group, as listGroups has them. Refused (404) when there is no group with that id.
export function getGroup(groupId, apiKey) {
  return call("GET", `/groups/${id(groupId)}`, { apiKey });
}

// group: { name, slug, notificationIds }; name and slug are required.
export function createGroup(group, apiKey) {
  return call("POST", "/groups", { body: group, apiKey });
}

// changes: { name, slug, notificationIds }; whatever is left out keeps its value.
// notificationIds replaces the group's whole list of notifications.
export function updateGroup(groupId, changes, apiKey) {
  return call("PUT", `/groups/${id(groupId)}`, { body: changes, apiKey });
}

// Refused (409) while devices, users or roles are still in the group: move the devices with
// setDeviceGroup, take the users out with updateUser, and delete or move the roles first.
export function deleteGroup(groupId, apiKey) {
  return call("DELETE", `/groups/${id(groupId)}`, { apiKey });
}

// Every notification ({ id, name, slug, application_id, group_ids }), by name. Needs no API key.
export function listNotifications() {
  return call("GET", "/notifications");
}

// One notification, as listNotifications has them. Needs no API key. Refused (404) when there is none with that id.
export function getNotification(notificationId) {
  return call("GET", `/notifications/${id(notificationId)}`);
}

// Whether this notification belongs to this application. Needs no API key. Refused (404) when
// there is no notification with that id.
export async function isNotificationInApplication(notificationId, applicationId) {
  const notification = await getNotification(notificationId);
  return notification.application_id === applicationId;
}

// The notifications in one group, by name. Needs no API key. The signed-in user's own are
// already in the store, under each of their groups.
export function listNotificationsByGroup(groupId) {
  return call("GET", `/groups/${id(groupId)}/notifications`);
}

// ['a', 'b'] -> 'group_ids=a&group_ids=b': how the server takes a list in a link.
const groupQuery = (groupIds) =>
  groupIds.map((groupId) => `group_ids=${id(groupId)}`).join("&");

// The notifications in any of these groups, each once, as listNotifications has them, by
// name. Needs no API key. Refused (422) when groupIds is empty.
export function searchNotificationsByGroups(groupIds) {
  return call("GET", `/groups/notifications?${groupQuery(groupIds)}`);
}

// notification: { name, slug, applicationId }, all required. It is in no group until a
// group's notificationIds lists it (updateGroup).
export function createNotification(notification, apiKey) {
  return call("POST", "/notifications", { body: notification, apiKey });
}

// changes: { name, slug, applicationId }; whatever is left out keeps its value. Refused (404)
// when there is no notification with that id.
export function updateNotification(notificationId, changes, apiKey) {
  return call("PUT", `/notifications/${id(notificationId)}`, {
    body: changes,
    apiKey,
  });
}

// Also takes it out of every group. Refused (404) when there is no notification with that id.
export function deleteNotification(notificationId, apiKey) {
  return call("DELETE", `/notifications/${id(notificationId)}`, { apiKey });
}

// Every application ({ id, name, slug }), by name. A notification belongs to one application.
export function listApplications(apiKey) {
  return call("GET", "/applications", { apiKey });
}

// One application, as listApplications has them. Refused (404) when there is none with that id.
export function getApplication(applicationId, apiKey) {
  return call("GET", `/applications/${id(applicationId)}`, { apiKey });
}

// application: { name, slug }, both required. Answers it as listApplications has them.
export function createApplication(application, apiKey) {
  return call("POST", "/applications", { body: application, apiKey });
}

// changes: { name, slug }; whatever is left out keeps its value. Refused (404) when there
// is no application with that id.
export function updateApplication(applicationId, changes, apiKey) {
  return call("PUT", `/applications/${id(applicationId)}`, {
    body: changes,
    apiKey,
  });
}

// Messages whose title or body has the keyword, newest first, in the same pages as fetchMessages.
// userId: who is signed in, so the search is among the messages fetchMessages answers for them.
export function searchMessagesByKeyword(keyword, apiKey, before, userId) {
  return call("POST", `/messages/keyword`, {
    body: { value: keyword, before, limit: PAGE_SIZE, userId },
    apiKey,
  });
}

// Search pages contain all matching messages, so skip general messages and return a full
// page of notification-linked results when possible.
export async function searchNotificationMessagesByKeyword(
  keyword,
  apiKey,
  before,
  userId,
) {
  const messages = await collectNotificationMessages(
    (cursor) =>
      searchMessagesByKeyword(keyword, apiKey, cursor, userId),
    before,
  );
  return groupNotificationMessages(messages);
}

// Refused (409) while a notification still belongs to it, and (404) when there is no application with that id.
export function deleteApplication(applicationId, apiKey) {
  return call("DELETE", `/applications/${id(applicationId)}`, { apiKey });
}

// Everyone who can log in, by username, each with `role_id` and `role` (that role's slug,
// or null). Never their passwords.
export function listUsers(apiKey) {
  return call("GET", "/users", { apiKey });
}

// One user, as listUsers has them. Refused (404) when there is no user with that id.
export function getUser(userId, apiKey) {
  return call("GET", `/users/${id(userId)}`, { apiKey });
}

// One user as verifyCode answers them under `user`, as they are now: with their groups, and
// each group's notifications and users. Refused (404) when there is no user with that id.
export function getUserDetail(userId, apiKey) {
  return call("GET", `/users/${id(userId)}/detail`, { apiKey });
}

// The users in one group, as listUsers has them, by username. None when there is no such group.
export function listUsersByGroup(groupId, apiKey) {
  return call("GET", `/groups/${id(groupId)}/users`, { apiKey });
}

// The users in any of these groups, each once, as listUsers has them, by username.
// Refused (422) when groupIds is empty.
export function searchUsersByGroups(groupIds, apiKey) {
  return call("GET", `/groups/users?${groupQuery(groupIds)}`, { apiKey });
}

// user: { username, email, firstName, lastName, roleId, groupIds }; only username is required, but
// the login code goes to the email. Refused (409) when the username or the email is taken.
export function createUser(user, apiKey) {
  return call("POST", "/users", { body: user, apiKey });
}

// changes: { username, email, firstName, lastName, roleId, groupIds }; whatever is left
// out keeps its value. roleId is a role's id (listRoles), or null to take the user's role
// away. groupIds replaces the user's whole list of groups.
// Refused (409) when the username or the email is another user's.
export function updateUser(userId, changes, apiKey) {
  return call("PUT", `/users/${id(userId)}`, { body: changes, apiKey });
}

// The user can no longer log in, and their Clerk account is removed with them.
export function deleteUser(userId, apiKey) {
  return call("DELETE", `/users/${id(userId)}`, { apiKey });
}

// Every role ({ id, slug, group_id }), by group then slug. A role is in one group.
export function listRoles(apiKey) {
  return call("GET", "/roles", { apiKey });
}

// One role, as listRoles has them. Refused (404) when there is none with that id.
export function getRole(roleId, apiKey) {
  return call("GET", `/roles/${id(roleId)}`, { apiKey });
}

// role: { slug, groupId }, both required.
export function createRole(role, apiKey) {
  return call("POST", "/roles", { body: role, apiKey });
}

// changes: { slug, groupId }; whatever is left out keeps its value.
export function updateRole(roleId, changes, apiKey) {
  return call("PUT", `/roles/${id(roleId)}`, { body: changes, apiKey });
}

// Refused (409) while a user still has the role: give them another one, or none, with updateUser first.
export function deleteRole(roleId, apiKey) {
  return call("DELETE", `/roles/${id(roleId)}`, { apiKey });
}

// What users may do in notifications: one record per user and notification,
// { id, notification_id, user_id, operations }, by notification then user. operations lists
// "read", "write", both or neither; whichever, the record is what gets the user the notification's
// pushes and messages. Deleting the user or the notification removes the record.
export function listNotificationUsers(apiKey) {
  return call("GET", "/notification_users", { apiKey });
}

// One record, as listNotificationUsers has them. Refused (404) when there is none with that id.
export function getNotificationUser(notificationUserId, apiKey) {
  return call("GET", `/notification_users/${id(notificationUserId)}`, {
    apiKey,
  });
}

// notificationUser: { notificationId, userId, operations }; operations may be left out. Refused (422)
// when the notification or the user doesn't exist, and (409) when the pair already has a record.
export function createNotificationUser(notificationUser, apiKey) {
  return call("POST", "/notification_users", {
    body: notificationUser,
    apiKey,
  });
}

// operations replaces the record's whole list. The user and the notification can't be
// changed: delete the record and create another.
export function updateNotificationUser(notificationUserId, operations, apiKey) {
  return call("PUT", `/notification_users/${id(notificationUserId)}`, {
    body: { operations },
    apiKey,
  });
}

// The same for whoever knows the pair and not the record's id. notificationUser: { notificationId, userId,
// operations }, all required. Throws, and changes nothing, when the pair has no record.
// shortcut: looks among the 500 records listNotificationUsers answers, add a server route for the pair once there are more.
export async function updateNotificationUserByPair(
  { notificationId, userId, operations },
  apiKey,
) {
  const records = await listNotificationUsers(apiKey);
  const record = records.find(
    (one) => one.notification_id === notificationId && one.user_id === userId,
  );
  if (!record) {
    throw new Error("This user has no record for this notification");
  }
  return updateNotificationUser(record.id, operations, apiKey);
}

// The user can no longer do anything in the notification.
export function deleteNotificationUser(notificationUserId, apiKey) {
  return call("DELETE", `/notification_users/${id(notificationUserId)}`, {
    apiKey,
  });
}
