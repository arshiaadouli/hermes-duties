import {
  createNotification,
  deleteNotification,
  listApplications,
  updateNotification,
} from "../../api";
import { ConfirmDialog, FormDialog, useDialog } from "../../components/dialogs";
import { API_KEY } from "../../config";
import {
  MutedLine,
  NamedRows,
  NO_ACCOUNT,
  Section,
  sendChanges,
} from "./shared";

// The "Notifications" section: the notifications of the user's groups. An owner can add one
// with the + button of the heading, and change or delete each with the buttons of its row.

// The boxes of the dialogs that add and change a notification. A new one also asks for the
// application it belongs to.
const NOTIFICATION_FIELDS = [{ name: "name" }, { name: "slug" }];

// Adds a notification, and answers what to tell whoever added it: only the notifications of
// one's own groups are listed on the screen, and a new one is in no group.
async function addNotification(values) {
  if (!values.applicationId) {
    throw new Error("Nothing saved: no application was chosen.");
  }
  const notification = await createNotification(values, API_KEY);
  return `Added the notification ${notification.name}. It is in none of your groups, so it is not listed here.`;
}

// notifications: those of `groups`, each once.
// groups: the user's. undefined when the phone's copy of the account is from before it
// listed them.
// save(work): the screen's. It runs `work` (the dialog's calls to the server), shows the
// error or the notice that comes of it, and loads the lists again.
// setError, setNotice: they set the screen's two banners.
export default function NotificationsSection({
  notifications,
  groups,
  isOwner,
  save,
  setError,
  setNotice,
}) {
  // One per dialog: what it was opened with, null while it is closed.
  // adding: { applications }, without them while the server is asked: the dialog shows once
  // they are here.
  const [adding, setAdding] = useDialog();
  const [editing, setEditing] = useDialog(); // the notification
  const [deleting, setDeleting] = useDialog(); // the notification

  function openAdding() {
    setError("");
    setNotice("");
    const asked = {};
    setAdding(asked);
    listApplications(API_KEY)
      .then((applications) =>
        // Unless another button was pressed meanwhile: the last press decides what opens.
        setAdding((now) => (now === asked ? { applications } : now)),
      )
      .catch((e) => setError(e.message || "Could not load the applications"));
  }

  // An account saved before groups carried their notifications has none in them.
  const hasNotifications = groups?.every((group) => group.notifications);

  return (
    <>
      <Section title="Notifications" onInsert={isOwner ? openAdding : undefined}>
        {notifications.length ? (
          <NamedRows
            label="Notifications"
            items={notifications}
            onEdit={isOwner ? setEditing : undefined}
            onDelete={isOwner ? setDeleting : undefined}
          />
        ) : (
          <MutedLine>
            {hasNotifications ? "Your groups have no notifications." : NO_ACCOUNT}
          </MutedLine>
        )}
      </Section>
      {/* The dialogs are beside the card, not in it: they open while it is collapsed too. */}
      {adding?.applications && (
        <FormDialog
          title="Insert notification information"
          fields={[
            ...NOTIFICATION_FIELDS,
            {
              name: "applicationId",
              label: "application",
              choices: adding.applications.map((application) => ({
                value: application.id,
                label: application.name,
              })),
            },
          ]}
          onClose={() => setAdding(null)}
          onSave={(values) => save(() => addNotification(values))}
        />
      )}
      {editing && (
        <FormDialog
          title="Edit notification information"
          fields={NOTIFICATION_FIELDS}
          values={editing}
          onClose={() => setEditing(null)}
          onSave={(values) =>
            save(() => sendChanges(updateNotification, editing, values))
          }
        />
      )}
      {deleting && (
        <ConfirmDialog
          title="Delete the notification"
          question={`Delete the notification ${deleting.name}? It is taken out of every group and cannot be brought back.`}
          onClose={() => setDeleting(null)}
          onConfirm={() => save(() => deleteNotification(deleting.id, API_KEY))}
        />
      )}
    </>
  );
}
