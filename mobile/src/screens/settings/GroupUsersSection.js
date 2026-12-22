import { listRoles, listUsers, updateUser } from "../../api";
import { ConfirmDialog, FormDialog, useDialog } from "../../components/dialogs";
import { API_KEY } from "../../config";
import {
  changed,
  fullName,
  MutedLine,
  NamedRows,
  NO_ACCOUNT,
  Section,
  takeOut,
} from "./shared";

// A "Users in <group>" section: everyone in one of the user's groups, as the server listed
// them at sign-in or when asked again after a save. An owner can add a user to the group
// with the + button of the heading, change or replace each with the edit button of their
// row, and take each out with its delete button.

// What a user's role can be: none, or one of the server's roles. All of them, as a user can
// keep a role of another group; those are marked.
const roleChoices = (roles, group) => [
  { value: "", label: "No role" },
  ...roles.map((role) => ({
    value: role.id,
    label: role.slug || role.id,
    detail: role.group_id === group.id ? undefined : "Other group",
  })),
];

// What the dialog that edits a group's user shows of them: an empty box for what they lack.
const detailsOf = (user) => ({
  username: user.username,
  first_name: user.first_name ?? "",
  last_name: user.last_name ?? "",
  email: user.email ?? "",
  role_id: user.role_id ?? "",
});

// Saves the dialog that picks a user: puts the chosen user in the group, with what the
// dialog changed about them, and takes out the member they replace.
//   account   who is signed in
//   member    who the dialog was opened for; null when it adds a user
//   everyone  the server's users, as the dialog got them when it opened
async function saveMember(group, account, { member, everyone }, values) {
  const chosen = everyone.find((user) => user.username === values.username);
  if (!chosen) {
    throw new Error("Nothing saved: no user was chosen.");
  }
  const edits = changed(detailsOf(chosen), values);
  // Nothing on the server stops it, and an owner who did could not undo it in the app.
  if ("role_id" in edits && chosen.id === account.id) {
    throw new Error("Nothing saved: you cannot change your own role.");
  }
  // "No role" in the dialog: to the server that is null.
  if (edits.role_id === "") {
    edits.role_id = null;
  }
  const same = chosen.id === member?.id;
  if (same && !Object.keys(edits).length) {
    return; // the same user, as they were: nothing to change
  }
  // In before out: if the second call fails, nobody has been dropped from the group.
  await updateUser(
    chosen.id,
    same ? edits : { ...edits, group_ids: [...chosen.group_ids, group.id] },
    API_KEY,
  );
  if (member && !same) {
    await takeOut(member.id, group.id);
  }
}

// group: one of the groups of `account`, who is signed in.
// save(work): the screen's. It runs `work` (the dialog's calls to the server), shows the
// error or the notice that comes of it, and loads the lists again.
// setError, setNotice: they set the screen's two banners.
export default function GroupUsersSection({
  group,
  account,
  isOwner,
  save,
  setError,
  setNotice,
}) {
  const title = `Users in ${group.name}`;
  // The dialog that picks a user: { member, everyone, roles }, null while it is closed.
  //   member    who it changes or replaces; null when it adds a user
  //   everyone  the server's users. Missing while the server is asked: the dialog shows
  //             once they are here.
  //   roles     the server's roles, for the dialog of a member; none when it adds a user
  const [picking, setPicking] = useDialog();
  // The dialog that asks before a user is taken out of the group: that user.
  const [removing, setRemoving] = useDialog();

  // Opens the dialog that picks a user for the group by username: one to add, or (with
  // `member`) one to change that member or put another user in their place. It shows once
  // the server has said who there is: asked each time, so a user made a moment ago is offered.
  function openMember(member = null) {
    setError("");
    setNotice("");
    const asked = { member };
    setPicking(asked);
    Promise.all([listUsers(API_KEY), member ? listRoles(API_KEY) : []])
      .then(([everyone, roles]) =>
        // Unless another button was pressed meanwhile: the last press decides what opens.
        setPicking((now) =>
          now === asked ? { member, everyone, roles } : now,
        ),
      )
      // Nothing to close: the dialog does not show without its users.
      .catch((e) => setError(e.message || "Could not load the users"));
  }

  return (
    <>
      <Section
        title={title}
        onInsert={isOwner ? () => openMember() : undefined}
      >
        {group.users ? (
          <NamedRows
            label={title}
            items={group.users.map((user) => ({
              id: user.id,
              name: fullName(user),
              slug: user.username,
              // Not shown: the row's buttons get this item, and open their dialog for the user.
              user,
            }))}
            onEdit={isOwner ? (row) => openMember(row.user) : undefined}
            onDelete={isOwner ? (row) => setRemoving(row.user) : undefined}
          />
        ) : (
          // An account saved before groups carried their users has none in them.
          <MutedLine>{NO_ACCOUNT}</MutedLine>
        )}
      </Section>
      {/* The dialogs are beside the card, not in it: they open while it is collapsed too. */}
      {picking?.everyone && (
        <MemberDialog
          group={group}
          member={picking.member}
          everyone={picking.everyone}
          roles={picking.roles}
          onClose={() => setPicking(null)}
          onSave={(values) =>
            save(() => saveMember(group, account, picking, values))
          }
        />
      )}
      {removing && (
        <ConfirmDialog
          title="Take a user out of the group"
          question={`Take ${fullName(removing)} out of ${group.name}? Their account is kept.`}
          onClose={() => setRemoving(null)}
          onConfirm={() => save(() => takeOut(removing.id, group.id))}
        />
      )}
    </>
  );
}

// The dialog that picks a user for the group by username. Without `member` it adds the user
// that is picked. With one it shows that member's details: they can be changed, or another
// user picked to take the member's place.
function MemberDialog({ group, member, everyone, roles, onClose, onSave }) {
  const username = {
    name: "username",
    // Picked from the users not in the group yet (and the member being replaced), not typed.
    choices: everyone
      .filter(
        (user) => user.id === member?.id || !user.group_ids.includes(group.id),
      )
      .map((user) => ({
        value: user.username,
        detail: fullName(user),
        // For a member: choosing another username shows that user's details in place of
        // the last one's.
        fills: member && detailsOf(user),
      })),
  };

  if (!member) {
    return (
      <FormDialog
        title="Add a user to the group"
        fields={[username]}
        onClose={onClose}
        onSave={onSave}
      />
    );
  }
  return (
    <FormDialog
      title="Edit or replace a user in the group"
      fields={[
        username,
        { name: "first_name" },
        { name: "last_name" },
        { name: "email" },
        // Picked from the roles there are, not typed.
        { name: "role_id", label: "role", choices: roleChoices(roles, group) },
      ]}
      // Everything about the member as the server has them now (as the group lists them,
      // if it has them no longer).
      values={detailsOf(
        everyone.find((user) => user.id === member.id) ?? member,
      )}
      onClose={onClose}
      onSave={onSave}
    />
  );
}
