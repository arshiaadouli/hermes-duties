import { useEffect, useState } from "react";
import {
  createNotificationUser,
  listApplications,
  listNotificationUsers,
  deleteNotificationUser,
  updateNotificationUserByPair,
} from "../../api";
import { FormDialog, useDialog, ConfirmDialog } from "../../components/dialogs";
import { API_KEY } from "../../config";
import { fullName, MutedLine, NamedRows, Section } from "./shared";
// The "Notification users" section: what a user may do in a notification. The screen shows
// it to an owner only. The + button of the heading lets a user of the owner's groups read
// or write in a notification of those groups.

// What a user may do in a notification: any of these, so the dialog lets several be picked.
const OPERATIONS = [{ value: "read" }, { value: "write" }];
const EDIT_FIELDS = [{ name: "name" }, { name: "slug" }];
// account: who is signed in. users, notifications: those of their groups, each once.
// save(work): the screen's. It runs `work` (the dialog's calls to the server), shows the
// error or the notice that comes of it, and loads the lists again.
// setError: sets the screen's error banner.
export default function NotificationUsersSection({
  account,
  users,
  notifications,
  save,
  setError,
}) {
  // The records as the server has them ({ id, notification_id, user_id, operations }).
  // Asked when the section first shows and again after every save: a save ends with the
  // screen putting a new `account` in the store (reload in SettingsScreen.js), and
  // `[account]` below runs this effect again.
  const [records, setRecords] = useState([]);
  // Every application ({ id, name, slug }), by name: asked with the records, so both show at once.
  const [applications, setApplications] = useState([]);
  useEffect(() => {
    // An account saved before a user could be in many groups has no list.
    if (!account.groups) return;
    Promise.all([listNotificationUsers(API_KEY), listApplications(API_KEY)])
      .then(([records, applications]) => {
        setRecords(records);
        setApplications(applications);
      })
      .catch((e) => setError(e.message || "Could not load notification users"));
  }, [account]);

  // Who may do what, under the name of each notification: yours by name, then the others. The
  // server lists everyone's records: a user or notification outside your groups has no name
  // here, so it shows as its id.
  const notificationIds = new Set([
    ...notifications.map((one) => one.id),
    ...records.map((record) => record.notification_id),
  ]);
  const rowsByNotification = [...notificationIds]
    .map((id) => {
      const notification = notifications.find((one) => one.id === id);
      return {
        id,
        title: notification?.name ?? id,
        // undefined when it is not known here, as for a notification outside your groups.
        application: applications.find(
          (one) => one.id === notification?.application_id,
        ),
        items: records
          .filter((record) => record.notification_id === id)
          .map((record) => ({
            id: record.id,
            // userId, notificationId, operations: what the edit dialog starts with.
            userId: record.user_id,
            notificationId: record.notification_id,
            operations: record.operations,
            name:
              users.find((one) => one.id === record.user_id)?.username ??
              record.user_id,
            slug: record.operations.join(", ") || "nothing",
          })),
      };
    })
    .filter(({ items }) => items.length);
  // Those under the name of their application, and last the ones whose application is not known.
  const rowsByApplication = [...applications, undefined]
    .map((application) => ({
      id: application?.id ?? "other",
      title: application?.name ?? "Other notifications",
      rows: rowsByNotification.filter((one) => one.application === application),
    }))
    .filter(({ rows }) => rows.length);

  // The dialog that adds a record: true while it is open, null while it is closed.
  const [adding, setAdding] = useDialog();
  const [editing, setEditing] = useDialog(); // the record
  const [deleting, setDeleting] = useDialog(); // the record

  // Adds a record, and answers what to tell whoever added it.
  async function addRecord(values) {
    await createNotificationUser(values, API_KEY);
    // Both were picked from these lists, so both are found.
    const user = users.find((one) => one.id === values.userId);
    const notification = notifications.find(
      (one) => one.id === values.notificationId,
    );
    return `${fullName(user)} may now ${values.operations.join(" and ") || "do nothing"} in ${notification.name}.`;
  }

  const removeUserNotification = async (deleting, account) => {
    // The server refuses to delete a record that a user or a device is in, and the signed-in
    // user is in this one. So when they are its last user they are taken out first, and put
    // back if the delete fails all the same (for one, the record has devices).
    console.log("deleting", deleting.notificationId);
    console.log("account", account);

    const userNotificationId = deleting.id;
    await deleteNotificationUser(userNotificationId, API_KEY);
  };

  const editRecord = async (values) => {
    console.log(values);
    await updateNotificationUserByPair(values, API_KEY);
    return "The Item has been updated successfully";
  };
  return (
    <>
      <Section title="Notification users" onInsert={() => setAdding(true)}>
        {rowsByApplication.map(({ id, title, rows }) => (
          <Section key={id} title={title} className="p-2">
            {rows.map(({ id, title, items }) => (
              <Section key={id} title={title} nested className="p-4">
                <NamedRows
                  onEdit={setEditing}
                  onDelete={setDeleting}
                  label={`Users of ${title}`}
                  items={items}
                />
              </Section>
            ))}
          </Section>
        ))}
        <MutedLine>
          Use + to let a user of your groups read or write in a notification.
        </MutedLine>
      </Section>
      {/* The dialog is beside the card, not in it: it opens while the card is collapsed too. */}
      {adding && (
        <FormDialog
          title="Give a user access to a notification"
          // The names are createNotificationUser's; the choices show a name and keep its id.
          fields={[
            {
              name: "userId",
              label: "user",
              choices: users.map((user) => ({
                value: user.id,
                label: user.username,
              })),
            },
            {
              name: "notificationId",
              label: "notification",
              choices: notifications.map((notification) => ({
                value: notification.id,
                label: notification.name,
              })),
            },
            { name: "operations", choices: OPERATIONS, several: true },
          ]}
          onClose={() => setAdding(null)}
          onSave={(values) => save(() => addRecord(values))}
        />
      )}

      {editing && (
        <FormDialog
          title="Edit existing user-notification"
          // The names are createNotificationUser's; the choices show a name and keep its id.
          fields={[
            {
              name: "userId",
              label: "user",
              choices: users.map((user) => ({
                value: user.id,
                label: user.username,
              })),
            },
            {
              name: "notificationId",
              label: "notification",
              choices: notifications.map((notification) => ({
                value: notification.id,
                label: notification.name,
              })),
            },
            { name: "operations", choices: OPERATIONS, several: true },
          ]}
          values={editing}
          onClose={() => setEditing(null)}
          onSave={(values) => save(() => editRecord(values))}
        />
      )}
      {deleting && (
        <ConfirmDialog
          title="Delete the user notification"
          question={`Delete the user notification ${deleting.name}? It cannot be brought back.`}
          onClose={() => setDeleting(null)}
          onConfirm={() =>
            save(() => removeUserNotification(deleting, account))
          }
        />
      )}
    </>
  );
}
