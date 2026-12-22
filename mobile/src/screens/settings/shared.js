import { useState } from "react";
import { View } from "react-native";
import { useSelector } from "react-redux";
import MaterialIcons from "@expo/vector-icons/MaterialIcons";
import { getUser, updateUser } from "../../api";
import { Button } from "../../components/ui/button";
import { Card } from "../../components/ui/card";
import { Text } from "../../components/ui/text";
import { API_KEY } from "../../config";
import { cn } from "../../lib/utils";

// What the sections of the Settings screen share: the parts they are drawn with (Section,
// NamedRows, MutedLine), and a few helpers for what they show and send.

// A session from before the app kept the account has none saved.
export const NO_ACCOUNT = "Sign out and in again to load your details.";

// The small outlined button with an icon (edit, add, delete). In dark mode its border and
// icon are white: the theme's border is barely lighter than the card there, and the icon
// font is black unless told otherwise. dark:border-white: in a browser the button's own
// dark:border-input would win over a plain border-white.
function IconButton({ icon, className, ...props }) {
  const dark = useSelector((state) => state.colorScheme) === "dark";
  return (
    <Button
      variant="outline"
      size="sm"
      className={cn(dark && "border-white dark:border-white", className)}
      {...props}
    >
      <MaterialIcons name={icon} size={16} color={dark ? "white" : undefined} />
    </Button>
  );
}

// A card whose heading shows and hides what is inside it. With onEdit the heading has an
// edit button, and with onInsert a + button: a press calls the function, with nothing.
// A section's dialogs go beside its <Section>, not inside it: what is inside is unmounted
// while the section is collapsed, and its heading buttons work then too.
// nested: a section inside another one's card, drawn as a tinted band instead of a card.
export function Section({
  title,
  nested,
  onEdit,
  onInsert,
  children,
  className = "",
}) {
  const [open, setOpen] = useState(true);
  const Box = nested ? View : Card;
  return (
    <Box
      className={
        nested
          ? `border-t border-border ${className}`
          : `gap-0 py-0 ${className}`
      }
    >
      {/* The edit button is beside the heading button, not inside it: on web a button in a button is invalid HTML. */}
      <View className="flex-row items-center">
        <Button
          variant="ghost"
          className={cn(
            "h-auto flex-1 justify-between rounded-xl px-6 py-4 sm:h-auto",
            open && "rounded-b-none",
            nested && "rounded-none bg-muted py-3",
          )}
          onPress={() => setOpen(!open)}
          aria-expanded={open}
        >
          <Text className={cn("text-base font-semibold", nested && "text-sm")}>
            {title}
          </Text>
          {/* An arrowhead drawn as a view, as HeaderMenu draws its bars: up when open, down when closed. */}
          <View
            className={cn(
              "h-2.5 w-2.5 rotate-45 border-muted-foreground",
              open
                ? "mt-1 border-l-2 border-t-2"
                : "mb-1 border-b-2 border-r-2",
            )}
          />
        </Button>
        {onEdit && (
          <IconButton
            icon="edit"
            className="mr-4"
            onPress={() => onEdit()}
            aria-label={`Edit ${title}`}
          />
        )}
        {onInsert && (
          <IconButton
            icon="add"
            className="mr-4"
            onPress={() => onInsert()}
            aria-label={`Add ${title}`}
          />
        )}
      </View>
      {open ? children : null}
    </Box>
  );
}

// A line of grey text in a section: what it says when it has nothing to list.
export function MutedLine({ children }) {
  return (
    <Text className="border-t border-border px-6 py-3 text-sm text-muted-foreground">
      {children}
    </Text>
  );
}

// A table of things that have a name and a slug: groups, notifications, and users (their
// username as the slug). Each item is { id, name, slug }. With onEdit each row has an edit
// button, and with onDelete a delete button: they call it with the row's item.
export function NamedRows({ label, items, onEdit, onDelete }) {
  return (
    <View role="table" aria-label={label}>
      {items.map((item) => (
        <View
          key={item.id}
          role="row"
          className="flex-row items-center gap-4 border-t border-border px-6 py-3"
        >
          <Text role="rowheader" className="flex-1 text-sm">
            {item.name}
          </Text>
          <Text role="cell" className="text-sm text-muted-foreground">
            {item.slug}
          </Text>
          {onEdit && (
            <View role="cell">
              <IconButton
                icon="edit"
                onPress={() => onEdit(item)}
                aria-label={`Edit ${item.name}`}
              />
            </View>
          )}
          {onDelete && (
            <View role="cell">
              <IconButton
                icon="delete"
                onPress={() => onDelete(item)}
                aria-label={`Delete ${item.name}`}
              />
            </View>
          )}
        </View>
      ))}
    </View>
  );
}

// A user's name for a list: their first and last name, or their username when they have neither.
export const fullName = (user) =>
  [user.first_name, user.last_name].filter(Boolean).join(" ") || user.username;

// What a dialog changed of what it showed. Only that is sent: nobody gets a role or an empty
// name they did not have, and nothing that is older here than on the server is put back.
export const changed = (shown, values) =>
  Object.fromEntries(
    Object.entries(values).filter(([key, value]) => value !== shown[key]),
  );

// Saves an edit dialog: sends what it changed of `item`, with one of the update calls of
// api.js (updateUser, updateGroup, updateNotification).
export async function sendChanges(update, item, values) {
  const edits = changed(item, values);
  // The server refuses a change of nothing.
  if (Object.keys(edits).length) {
    await update(item.id, edits, API_KEY);
  }
}

// Takes a user out of a group on the server, and answers their record as it was before.
export async function takeOut(userId, groupId) {
  // Asked now: a group_ids put back from an old list would undo changes made since.
  const user = await getUser(userId, API_KEY);
  await updateUser(
    userId,
    { group_ids: user.group_ids.filter((id) => id !== groupId) },
    API_KEY,
  );
  return user;
}
