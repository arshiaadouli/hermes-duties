import React, { useEffect, useRef, useState } from "react";
import { ActivityIndicator, ScrollView, TextInput, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { useSignIn } from "@clerk/expo";
import { useDispatch } from "react-redux";
import { login, verifyCode } from "../api";
import { setAccount } from "../store";
import { Button } from "../components/ui/button";
import { Text } from "../components/ui/text";
import { cn } from "../lib/utils";

// As many digits as the server puts in its email (get_random_code in server/app/mail.py).
const CODE_LENGTH = 6;
const RESEND_WAIT_SECONDS = 60;

// Where Login sends the user once the server has emailed them a code.
// route.params.email is the address they gave.
export default function OtpScreen({ route }) {
  const { email } = route.params;
  const { signIn } = useSignIn();
  const dispatch = useDispatch();
  const [code, setCode] = useState("");
  const [focused, setFocused] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [secondsLeft, setSecondsLeft] = useState(RESEND_WAIT_SECONDS);
  const codeInput = useRef(null);
  const ready = code.length === CODE_LENGTH && !busy;

  // Counts down to when another code may be asked for.
  useEffect(() => {
    if (secondsLeft <= 0) {
      return;
    }
    const timer = setTimeout(() => setSecondsLeft(secondsLeft - 1), 1000);
    return () => clearTimeout(timer);
  }, [secondsLeft]);

  const onVerify = async () => {
    if (!ready) {
      return;
    }
    setBusy(true);
    setError("");
    try {
      // The server answers a right code with a one-use ticket. Clerk trades it for a
      // session, and App.js then shows Notifications. With the ticket comes the user's record and
      // groups, kept in the store for Settings.
      const { ticket, user } = await verifyCode(email, code);
      let { error: refused } = await signIn.ticket({ ticket });
      if (!refused) {
        ({ error: refused } = await signIn.finalize());
      }
      if (refused) {
        throw refused;
      }
      dispatch(setAccount(user));
    } catch (e) {
      setError(e.message || "Could not sign in");
    } finally {
      setBusy(false);
    }
  };

  const onResend = async () => {
    setError("");
    setCode("");
    setSecondsLeft(RESEND_WAIT_SECONDS);
    codeInput.current?.focus();
    try {
      await login(email);
    } catch (e) {
      setError(e.message || "Could not send a new code");
      setSecondsLeft(0);
    }
  };

  // Laid out as LoginScreen is. No logo here: the keyboard is open from the start, and
  // both buttons must stay above it.
  return (
    <SafeAreaView
      className="flex-1 bg-background"
      edges={["left", "right", "bottom"]}
    >
      <ScrollView
        contentContainerClassName="w-full max-w-sm gap-8 self-center px-6 pb-6 pt-4 md:pt-16"
        keyboardShouldPersistTaps="handled"
      >
        <View className="items-center gap-3">
          <Text variant="h1" className="text-3xl">
            Enter code
          </Text>
          <Text variant="muted" className="text-center">
            Enter the {CODE_LENGTH}-digit code sent to{" "}
            <Text className="text-sm font-semibold">{email}</Text>.
          </Text>
        </View>

        <View className="gap-4">
          <View>
            {/* Only a picture of the code: the field below is what is typed into and read out. */}
            <View className="flex-row gap-2" aria-hidden>
              {Array.from({ length: CODE_LENGTH }, (_, i) => (
                <View
                  key={i}
                  className={cn(
                    "h-14 flex-1 items-center justify-center rounded-lg border border-input bg-card shadow-sm shadow-black/5",
                    // The box the next digit goes in.
                    focused &&
                      i === Math.min(code.length, CODE_LENGTH - 1) &&
                      "border-2 border-primary",
                  )}
                >
                  <Text className="text-xl font-medium">{code[i]}</Text>
                </View>
              ))}
            </View>
            {/* One real field, see-through and laid over the boxes, so a tap on any box, a paste
                and the keyboard's own code suggestion all work as in any field. Not fully
                invisible: an iPhone ignores taps on what has no opacity at all. */}
            <TextInput
              ref={codeInput}
              className="absolute inset-0 text-base opacity-[0.02]"
              value={code}
              onChangeText={(text) =>
                setCode(text.replace(/\D/g, "").slice(0, CODE_LENGTH))
              }
              onFocus={() => setFocused(true)}
              onBlur={() => setFocused(false)}
              onSubmitEditing={onVerify}
              autoFocus
              caretHidden
              inputMode="numeric"
              autoComplete="one-time-code"
              textContentType="oneTimeCode"
              accessibilityLabel={`${CODE_LENGTH}-digit code`}
            />
          </View>

          {error ? (
            <Text
              className="overflow-hidden rounded-lg bg-destructive/10 px-3 py-2 text-sm text-destructive"
              role="alert"
            >
              {error}
            </Text>
          ) : null}
          <Button
            size="lg"
            className="h-12 rounded-lg sm:h-12"
            onPress={onVerify}
            disabled={!ready}
            aria-busy={busy}
          >
            {busy ? (
              <ActivityIndicator className="text-primary-foreground" />
            ) : (
              <Text>Verify</Text>
            )}
          </Button>
          <Button
            variant="ghost"
            size="lg"
            className="h-12 rounded-lg sm:h-12"
            onPress={onResend}
            disabled={secondsLeft > 0}
          >
            <Text>
              {secondsLeft > 0
                ? `Send a new code in ${secondsLeft}s`
                : "Send a new code"}
            </Text>
          </Button>
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}
