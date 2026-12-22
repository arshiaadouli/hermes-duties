import { createGroup, deleteGroup, updateGroup, updateUser } from "../../api";
import { ConfirmDialog, FormDialog, useDialog } from "../../components/dialogs";
import { API_KEY } from "../../config";
import {
  MutedLine,
  NamedRows,
  NO_ACCOUNT,
  Section,
  sendChanges,
  takeOut,
} from "./shared";

// The "Groups" section: the groups the user is in. An owner can add a group with the +
// button of the heading, and change or delete each with the buttons of its row.

// The boxes of the dialogs that add and change a group.
const GROUP_FIELDS = [{ name: "name" }, { name: "slug" }];

// Adds a group, and answers what to tell whoever added it: only one's own groups are listed
// on the screen, and they are not in the new one.
async function addGroup(values) {
  const group = await createGroup(values, API_KEY);
  return `Added the group ${group.name}. You are not in it, so it is not listed here.`;
}

// Deletes a group. The server refuses to delete a group that a user or a device is in, and
// the signed-in user is in this one. So when they are its last user they are taken out
// first, and put back if the delete fails all the same (for one, the group has devices).
async function removeGroup(group, account) {
  const alone = group.users?.every((user) => user.id === account.id);
  const me = alone ? await takeOut(account.id, group.id) : null;
  try {
    await deleteGroup(group.id, API_KEY);
  } catch (e) {
    if (me) {
      await updateUser(me.id, { group_ids: me.group_ids }, API_KEY);
    }
    throw e;
  }
}

// groups: those of `account`, who is signed in. undefined when the phone's copy of the
// account is from before it listed them.
// save(work): the screen's. It runs `work` (the dialog's calls to the server), shows the
// error or the notice that comes of it, and loads the lists again.
export default function GroupsSection({ groups, account, isOwner, save }) {
  // One per dialog: what it was opened with, null while it is closed.
  const [adding, setAdding] = useDialog();
  const [editing, setEditing] = useDialog(); // the group
  const [deleting, setDeleting] = useDialog(); // the group

  return (
    <>
      <Section
        title="Groups"
        onInsert={isOwner ? () => setAdding(true) : undefined}
      >
        {groups?.length ? (
          <NamedRows
            label="Groups"
            items={groups}
            onEdit={isOwner ? setEditing : undefined}
            onDelete={isOwner ? setDeleting : undefined}
          />
        ) : (
          // An account saved before a user could be in many groups has no list.
          <MutedLine>
            {groups ? "You are not in a group." : NO_ACCOUNT}
          </MutedLine>
        )}
      </Section>
      {/* The dialogs are beside the card, not in it: they open while it is collapsed too. */}
      {adding && (
        <FormDialog
          title="Insert group information"
          fields={GROUP_FIELDS}
          onClose={() => setAdding(null)}
          onSave={(values) => save(() => addGroup(values))}
        />
      )}
      {editing && (
        <FormDialog
          title="Edit group information"
          fields={GROUP_FIELDS}
          values={editing}
          onClose={() => setEditing(null)}
          onSave={(values) =>
            save(() => sendChanges(updateGroup, editing, values))
          }
        />
      )}
      {deleting && (
        <ConfirmDialog
          title="Delete the group"
          question={`Delete the group ${deleting.name}? It cannot be brought back.`}
          onClose={() => setDeleting(null)}
          onConfirm={() => save(() => removeGroup(deleting, account))}
        />
      )}
    </>
  );
}
