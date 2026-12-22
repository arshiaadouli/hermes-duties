import { createContext, useContext, useId, useState } from "react";
import { ScrollView, View } from "react-native";
import { Button } from "./ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "./ui/dialog";
import { Input } from "./ui/input";
import { Text } from "./ui/text";
import { cn } from "../lib/utils";

// What both dialogs are: a window with a title, something under it, Cancel and a button
// that confirms.
function Frame({ title, confirmLabel, onClose, onConfirm, children }) {
  return (
    // hidden: a Dialog leaves an empty View in the place where it is mounted, and in a list
    // laid out with a gap that View would get a gap of its own. The window is not inside it
    // (a phone draws it in the <PortalHost /> of App.js, a browser at the end of the page),
    // so nothing that shows is hidden.
    <Dialog open onOpenChange={(open) => !open && onClose()} className="hidden">
      <DialogContent className="w-full max-w-md rounded-lg border border-border bg-background p-16 shadow-lg">
        <DialogHeader>
          <DialogTitle className="mt-5 mb-5">{title}</DialogTitle>
          {children}
        </DialogHeader>
        <DialogFooter>
          <Button variant="outline" onPress={onClose}>
            <Text>Cancel</Text>
          </Button>
          <Button
            onPress={() => {
              // Closed first, so no dialog stays open over what confirming it starts.
              onClose();
              onConfirm();
            }}
          >
            <Text>{confirmLabel}</Text>
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

// Asks before something is done.
//   question      what it asks
//   confirmLabel  what the button that does it says
//   onClose       the dialog is to go away: Cancel, its X, a press outside it, the back
//                 button, and the confirm button too. Unmount the dialog in it.
//   onConfirm     the confirm button was pressed. Called after onClose.
export function ConfirmDialog({
  title,
  question,
  confirmLabel = "Delete",
  onClose,
  onConfirm,
}) {
  return (
    <Frame
      title={title}
      confirmLabel={confirmLabel}
      onClose={onClose}
      onConfirm={onConfirm}
    >
      <DialogDescription>{question}</DialogDescription>
    </Frame>
  );
}

// Collects a value for each of its fields.
//   fields   what it shows, from top to bottom. Each is { name, label, choices, several }:
//              name     the key of its value in `values` and in what onSave gets
//              label    what the dialog calls it. Left out: its name.
//              choices  the field is picked from this list, not typed. Each choice is
//                       { value, label, detail, fills }: it shows as its label (left out:
//                       its value), with `detail` in grey beside it. `fills` is
//                       { name: value } for other fields, put in them when it is picked.
//              several  true: any number of the choices can be picked, so the value is a list
//   values   what the fields start with: { name: value }. Left out: every field is empty.
//   onClose  as ConfirmDialog's
//   onSave   Save was pressed: gets { name: value } for every field, as the user left
//            them. Called after onClose.
export function FormDialog({ title, fields, values: shown, onClose, onSave }) {
  // `shown` is what the fields start with; `values`, what they hold now.
  const [values, setValues] = useState(() =>
    Object.fromEntries(
      fields.map((field) => [
        field.name,
        shown ? shown[field.name] : field.several ? [] : "",
      ]),
    ),
  );
  // The name of the field whose list of choices is open.
  const [openField, setOpenField] = useState(null);

  const change = (changes) =>
    setValues((values) => ({ ...values, ...changes }));

  // A choice in the open list was pressed.
  function pick(field, choice) {
    if (field.several) {
      // In or out, and the list stays open for the next one.
      const picked = values[field.name];
      change({
        [field.name]: picked.includes(choice.value)
          ? picked.filter((one) => one !== choice.value)
          : [...picked, choice.value],
      });
    } else {
      change({ [field.name]: choice.value, ...choice.fills });
      setOpenField(null);
    }
  }

  return (
    <Frame
      title={title}
      confirmLabel="Save"
      onClose={onClose}
      onConfirm={() => onSave(values)}
    >
      {fields.map((field) => {
        const value = values[field.name];
        const label = field.label ?? field.name;
        const listOpen = openField === field.name;
        // What the button of a picked field says.
        const picked = field.choices && (pickedText(field, value) || "Choose…");
        return (
          <View key={field.name} className="gap-1">
            <View className="flex-row items-center gap-2 rounded-md border border-border bg-background px-10 py-2">
              <Text className="text-sm font-semibold">{label}:</Text>
              {/* Each control carries its label as its name: a screen reader does not read the text beside it. */}
              {field.choices ? (
                <Button
                  variant="outline"
                  className="flex-1 justify-between"
                  onPress={() => setOpenField(listOpen ? null : field.name)}
                  aria-expanded={listOpen}
                  aria-label={`${label}: ${picked}`}
                >
                  <Text>{picked}</Text>
                  {/* The arrowhead of the Settings sections: up when open, down when closed. */}
                  <View
                    className={cn(
                      "h-2 w-2 rotate-45 border-muted-foreground",
                      listOpen
                        ? "mt-1 border-l-2 border-t-2"
                        : "mb-1 border-b-2 border-r-2",
                    )}
                  />
                </Button>
              ) : (
                // A user without a first name has null for it: an empty box.
                // Kept as typed: a phone would start an email, a username or a slug with a
                // capital letter, and the server tells Alice@… from alice@….
                <Input
                  value={value ?? ""}
                  onChangeText={(text) => change({ [field.name]: text })}
                  className="flex-1"
                  aria-label={label}
                  autoCapitalize="none"
                  autoCorrect={false}
                />
              )}
            </View>
            {listOpen && (
              <Choices
                field={field}
                label={label}
                value={value}
                onPick={(choice) => pick(field, choice)}
              />
            )}
          </View>
        );
      })}
    </Frame>
  );
}

// The list a field is picked from, under the field's button.
function Choices({ field, label, value, onPick }) {
  if (!field.choices.length) {
    return (
      <Text className="text-sm text-muted-foreground">
        Nothing left to choose.
      </Text>
    );
  }
  return (
    // Its own scrolling: there can be hundreds of choices.
    <ScrollView
      role={field.several ? "group" : "menu"}
      aria-label={`Choose ${label}`}
      className="max-h-60 rounded-md border border-border"
      nestedScrollEnabled
      // With the phone's keyboard up, a press picks the choice instead of only hiding the keyboard.
      keyboardShouldPersistTaps="handled"
    >
      {field.choices.map((choice) => {
        const picked = field.several && value.includes(choice.value);
        return (
          <Button
            key={choice.value}
            variant="ghost"
            role={field.several ? "checkbox" : "menuitem"}
            aria-checked={field.several ? picked : undefined}
            className="justify-between"
            onPress={() => onPick(choice)}
          >
            <Text>{choice.label ?? choice.value}</Text>
            <Text className="text-muted-foreground">
              {picked && "✓ "}
              {choice.detail}
            </Text>
          </Button>
        );
      })}
    </ScrollView>
  );
}

// What the button of a picked field says: the label of the choice that is picked, or of
// each one. A value that is not among the choices shows as it is.
function pickedText(field, value) {
  const labelOf = (one) =>
    field.choices.find((choice) => choice.value === one)?.label ?? one;
  return field.several ? value.map(labelOf).join(", ") : labelOf(value);
}

// Which dialog is open, for everything inside a <OneDialogAtATime>: { id, item }, or null.
//   id    which useDialog() it belongs to
//   item  what it was opened with
const OpenDialog = createContext(null);

// Goes around the part of a screen that keeps its dialogs with useDialog().
export function OneDialogAtATime({ children }) {
  const state = useState(null);
  return <OpenDialog.Provider value={state}>{children}</OpenDialog.Provider>;
}

// useState(null) for a dialog: what the dialog was opened with (true, or the row it is
// about), and null while it is closed.
// What it adds to useState: one dialog is open at a time. Opening one closes whichever
// other was open, also one that was opened but still waits for the server before it shows.
// So the last button pressed decides what opens.
export function useDialog() {
  const state = useContext(OpenDialog);
  if (!state) {
    throw new Error("useDialog needs a <OneDialogAtATime> around it.");
  }
  // The one dialog that is open, { id, item }, or null.
  const [current, setCurrent] = state;
  // Tells this dialog from the others.
  const id = useId();
  // What this dialog was opened with: null when the open dialog is another one, or none is.
  const itemIn = (dialog) => (dialog?.id === id ? dialog.item : null);

  // As a setter of useState, it also takes a function: (the item now) => the next item.
  function setItem(next) {
    setCurrent((dialog) => {
      const now = itemIn(dialog);
      const item = typeof next === "function" ? next(now) : next;
      // Nothing to change. A late answer for a dialog that was replaced ends here too.
      if (item === now) {
        return dialog;
      }
      return item === null ? null : { id, item };
    });
  }

  return [itemIn(current), setItem];
}
