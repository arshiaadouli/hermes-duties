import { getItem, removeItem, setItem } from "./localStorage";
import { configureStore, createSlice } from "@reduxjs/toolkit";

const STORAGE_KEY = "account";

function normalizeAccount(user) {
  if (!user?.groups) {
    return user;
  }

  return {
    ...user,
    groups: user.groups.map((group) => {
      const groupId = group.group_id ?? group.id;
      const applicationIds = Array.isArray(group.notifications)
        ? [
            ...new Set(
              group.notifications
                .map((notification) => notification?.application_id)
                .filter(Boolean),
            ),
          ]
        : (group.application_ids ?? []);

      return {
        ...group,
        id: group.id ?? groupId,
        group_id: groupId,
        application_ids: applicationIds,
      };
    }),
  };
}

// Who is signed in: the server's record of the user ({ id, username, email, first_name,
// last_name, role, group_ids }) with every group they are in under `groups`, and each
// group's notifications under its `notifications` and its users ({ id, username, first_name,
// last_name }) under its `users`. Each group also has `group_id` and the distinct
// `application_ids` referenced by its notifications.
// null while signed out. POST /login/verify answers it; Settings shows it, and asks for it
// again after each save there (getUserDetail in api.js).
const account = createSlice({
  name: "account",
  initialState: null,
  reducers: {
    setAccount: (state, action) => normalizeAccount(action.payload),
    // The server's newer answer about who is signed in: dropped after a sign-out.
    refreshAccount: (state, action) =>
      state && state.id === action.payload.id
        ? normalizeAccount(action.payload)
        : state,
  },
});

export const { setAccount, refreshAccount } = account.actions;

// "light" or "dark": the round button in the bottom right sets it (src/components/ThemeToggle.js).
const colorScheme = createSlice({
  name: "colorScheme",
  initialState: "light",
  reducers: {
    setColorScheme: (state, action) => action.payload,
  },
});

export const { setColorScheme } = colorScheme.actions;

export const store = configureStore({
  reducer: { account: account.reducer, colorScheme: colorScheme.reducer },
});

// The account is kept on the phone as well: after a restart Clerk brings the session back
// with no sign-in, so there is no answer from the server to fill the store with.
// shortcut: the saved copy is as old as the last sign-in or the last time Settings asked again after a save, so a change made elsewhere shows only after one of those; ask the server at start once it can check a Clerk session.
store.subscribe(() => {
  const current = store.getState().account;
  (current
    ? setItem(STORAGE_KEY, JSON.stringify(current))
    : removeItem(STORAGE_KEY)
  ).catch(console.warn);
});

// Puts the saved account back in the store, unless a sign-in has just filled it.
export async function loadAccount() {
  const saved = await getItem(STORAGE_KEY);
  if (saved && !store.getState().account) {
    store.dispatch(setAccount(JSON.parse(saved)));
  }
}
