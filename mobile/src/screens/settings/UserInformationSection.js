import { View } from "react-native";
import { createUser, updateUser } from "../../api";
import { FormDialog, useDialog } from "../../components/dialogs";
import { Text } from "../../components/ui/text";
import { API_KEY } from "../../config";
import { MutedLine, NO_ACCOUNT, Section, sendChanges } from "./shared";

// The "User information" section: who is signed in. Its edit button changes their own
// details. Its + button, for an owner, adds a user.

// The boxes of both dialogs.
const USER_FIELDS = [
  { name: "id" },
  { name: "first_name" },
  { name: "last_name" },
  { name: "username" },
  { name: "email" },
];

// Adds a user, and answers what to tell whoever added them: the new user is in no group yet,
// and only the users of one's own groups are listed on the screen.
async function addUser(values) {
  // A field left empty is not sent, so the server does not refuse it as a bad value.
  const filled = Object.fromEntries(
    Object.entries(values).filter(([, value]) => value !== ""),
  );
  const user = await createUser(filled, API_KEY);
  return `Added the user ${user.username}. Add them to a group with its + button.`;
}

// account: who is signed in; null when the phone has no copy of it.
// notifications: those of their groups, each once.
// save(work): the screen's. It runs `work` (the dialog's calls to the server), shows the
// error or the notice that comes of it, and loads the lists again.
export default function UserInformationSection({
  account,
  notifications,
  isOwner,
  save,
}) {
  // One per dialog: what it was opened with, null while it is closed.
  const [editing, setEditing] = useDialog(); // the account as it was when it opened
  const [adding, setAdding] = useDialog();

  return (
    <>
      <Section
        title="User information"
        // Without an account there is nothing to edit.
        onEdit={account ? () => setEditing(account) : undefined}
        onInsert={isOwner ? () => setAdding(true) : undefined}
      >
        <Rows
          label="User information"
          rows={[
            ["ID", account?.id],
            ["Username", account?.username],
            ["Email", account?.email],
            ["First name", account?.first_name],
            ["Last name", account?.last_name],
            ["Role", account?.role],
            ["Notifications", notifications.map((n) => n.name).join(", ")],
          ]}
          empty={NO_ACCOUNT}
        />
      </Section>
      {/* The dialogs are beside the card, not in it: they open while it is collapsed too. */}
      {editing && (
        <FormDialog
          title="Edit user information"
          fields={USER_FIELDS}
          values={editing}
          onClose={() => setEditing(null)}
          onSave={(values) =>
            save(() => sendChanges(updateUser, editing, values))
          }
        />
      )}
      {adding && (
        <FormDialog
          title="Insert user information"
          fields={USER_FIELDS}
          onClose={() => setAdding(null)}
          onSave={(values) => save(() => addUser(values))}
        />
      )}
    </>
  );
}

// A table of [name, value] rows, without the rows that have no value. `empty` is what to
// say when none has one.
function Rows({ label, rows, empty }) {
  const filled = rows.filter(([, value]) => value);
  if (!filled.length) {
    return <MutedLine>{empty}</MutedLine>;
  }
  return (
    <View role="table" aria-label={label}>
      {filled.map(([name, value]) => (
        <View
          key={name}
          role="row"
          className="flex-row gap-4 border-t border-border px-6 py-3"
        >
          <Text role="rowheader" className="w-24 text-sm text-muted-foreground">
            {name}
          </Text>
          <Text role="cell" className="flex-1 text-sm">
            {value}
          </Text>
        </View>
      ))}
    </View>
  );
}
