import { useEffect, useState } from "react";
import { ScrollView } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { useDispatch, useSelector } from "react-redux";
import { getUserDetail } from "../api";
import { OneDialogAtATime } from "../components/dialogs";
import { Text } from "../components/ui/text";
import { hideFooterWhileScrolling } from "../components/FooterMenu";
import { API_KEY } from "../config";
import { refreshAccount } from "../store";
import NotificationsSection from "./settings/NotificationsSection";
import NotificationUsersSection from "./settings/NotificationUsersSection";
import GroupsSection from "./settings/GroupsSection";
import GroupUsersSection from "./settings/GroupUsersSection";
import UserInformationSection from "./settings/UserInformationSection";
import { Button } from "../components/ui/button";
import MaterialIcons from "@expo/vector-icons/MaterialIcons";
import { useAuth } from "@clerk/expo";
import { ConfirmDialog } from "../components/dialogs";
import Toast from "react-native-toast-message";
// The Settings screen. Each of its sections is a file in ./settings, which draws its own
// list and owns its own dialogs. This file gives the sections the account from the store,
// and `save`, which every dialog's Save or Delete goes through.
//
// To add a section: write ./settings/<Name>Section.js and put it among the others at the end
// of this file. Start from GroupsSection.js when its list is in the account, and from
// NotificationUsersSection.js when it asks the server for its own list: the comment on its
// useEffect says how that list is loaded again after a save.
export default function SettingsScreen() {
  const DESTRUCTIVE = "#ef4444";
  const { signOut } = useAuth();
  // What last went wrong, to show the user.
  const [error, setError] = useState("");
  // What the last save did that the lists below do not show.
  const [notice, setNotice] = useState("");
  const dispatch = useDispatch();
  // The server's record of who signed in, with their groups (src/store.js).
  const account = useSelector((state) => state.account);
  // An account saved before a user could be in many groups has no list.
  const groups = account?.groups;
  const isOwner = account?.role === "owner";
  const [asking, setAsking] = useState(false);
  // The notifications of the user's groups, each once (one can be in several groups), by name.
  const notifications = [
    ...new Map(
      (groups ?? [])
        .flatMap((group) => group.notifications ?? [])
        .map((notification) => [notification.id, notification]),
    ).values(),
  ].sort((a, b) => a.name.localeCompare(b.name));

  // The users of the user's groups, each once (one can be in several groups), by username.
  const users = [
    ...new Map(
      (groups ?? [])
        .flatMap((group) => group.users ?? [])
        .map((user) => [user.id, user]),
    ).values(),
  ].sort((a, b) => a.username.localeCompare(b.username));

  // Puts the account as the server has it now in the store, so the lists show what a save
  // changed.
  // shortcut: when this fails, or is answered after a later one's answer, the lists (and the copy kept on the phone) stay older than the server until the next confirmed dialog or sign-in; ask again when the screen opens and drop answers older than the one shown, once that is seen in use.
  async function reload() {
    try {
      dispatch(refreshAccount(await getUserDetail(account.id, API_KEY)));
    } catch (e) {
      // Under the save's own error, when that failed too: the lists may be old either way.
      const old = `Could not load the lists again, so they may be out of date: ${e.message}`;
      setError((failed) => `${failed}\n${old}`.trimStart());
    }
  }

  useEffect(() => {
    if (error) {
      Toast.show({
        type: "error",
        text1: error,
      });
    }
    if (notice) {
      Toast.show({
        type: "success",
        text1: notice,
      });
    }
  }, [error, notice]);

  // What a dialog's Save or Delete does, after the dialog has closed. `work` is the
  // section's part: an async function that makes the dialog's calls to the server.
  // This clears both banners, runs it, shows its error if it fails, and then asks for the
  // account again: also after a failure, which may have changed the server before it failed.
  // A text that `work` answers is shown as the notice.
  async function save(work) {
    setError("");
    setNotice("");
    try {
      const notice = await work();
      if (typeof notice === "string") {
        setNotice(notice);
      }
    } catch (e) {
      setError(e.message || "Could not save");
    }
    await reload();
  }

  return (
    <SafeAreaView
      className="flex-1 bg-background"
      edges={["left", "right", "bottom"]}
    >
      {/* pb-24: room under the last section for the footer menu, which floats over the screen. */}
      <ScrollView
        contentContainerClassName="w-full max-w-xl gap-4 self-center p-4 pb-24"
        onScroll={hideFooterWhileScrolling}
      >
        {/* {error ? (
          <Text
            className="overflow-hidden rounded-lg bg-destructive/10 px-3 py-2 text-sm text-destructive"
            role="alert"
          >
            {error}
          </Text>
        ) : null} */}
        {/* {notice ? (
          <Text
            className="overflow-hidden rounded-lg bg-muted px-3 py-2 text-sm"
            role="status"
          >
            {notice}
          </Text>
        ) : null} */}
        {/* The sections keep their dialogs with useDialog(), which has one open at a time. */}
        <OneDialogAtATime>
          <UserInformationSection
            account={account}
            notifications={notifications}
            isOwner={isOwner}
            save={save}
          />
          <GroupsSection
            groups={groups}
            account={account}
            isOwner={isOwner}
            save={save}
          />
          {/* One section for each of the user's groups. */}
          {(groups ?? []).map((group) => (
            <GroupUsersSection
              key={group.id}
              group={group}
              account={account}
              isOwner={isOwner}
              save={save}
              setError={setError}
              setNotice={setNotice}
            />
          ))}
          <NotificationsSection
            notifications={notifications}
            groups={groups}
            isOwner={isOwner}
            save={save}
            setError={setError}
            setNotice={setNotice}
          />
          {/* What a user may do in a notification. Owners only, like the other + buttons. */}
          {isOwner && (
            <NotificationUsersSection
              account={account}
              users={users}
              notifications={notifications}
              save={save}
              setError={setError}
            />
          )}

          <Button
            variant=""
            className={
              "h-auto grow bg-white hover:bg-muted flex-col gap-0.5 rounded-full px-1 py-1.5 sm:h-auto"
            }
            onPress={() => setAsking(true)}
          >
            <MaterialIcons name="logout" size={22} color={DESTRUCTIVE} />
            <Text className="text-xs text-destructive">Sign out</Text>
          </Button>
          {asking && (
            <ConfirmDialog
              title="Sign out"
              question="Sign out of this device?"
              confirmLabel="Sign out"
              onClose={() => setAsking(false)}
              onConfirm={() => signOut()}
            />
          )}
        </OneDialogAtATime>
      </ScrollView>
      <Toast />
    </SafeAreaView>
  );
}
