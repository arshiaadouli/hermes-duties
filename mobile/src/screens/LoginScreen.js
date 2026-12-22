import React, { useRef, useState } from "react";
import { ActivityIndicator, ScrollView, View } from "react-native";
import { Image } from "expo-image";
import { SafeAreaView } from "react-native-safe-area-context";
import { login } from "../api";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import { Text } from "../components/ui/text";

export default function LoginScreen({ navigation }) {
  const [email, setEmail] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const emailInput = useRef(null);
  const ready = email.trim() && !busy;

  const onSubmit = async () => {
    if (!ready) {
      return;
    }
    setBusy(true);
    setError("");
    try {
      // The server emails a code to an address in its users collection; the next screen takes it.
      // Trimmed: a keyboard's suggestion adds a space, and the server matches the address exactly.
      const address = email.trim();
      await login(address);
      navigation.navigate("Otp", { email: address });
    } catch (e) {
      setError(e.message || "Could not sign in");
    } finally {
      setBusy(false);
    }
  };

  // Each label is tied to its input: htmlFor/id for a click in a browser, onPress on a phone.
  // The content sits near the top, not the middle, so the keyboard does not cover the button.
  return (
    <SafeAreaView className="flex-1 bg-background">
      <ScrollView
        contentContainerClassName="w-full max-w-sm gap-8 self-center px-6 pb-6 pt-10 md:pt-24"
        keyboardShouldPersistTaps="handled"
      >
        <View className="items-center gap-3">
          <View className="mb-2 h-20 w-20 items-center justify-center rounded-2xl border border-border bg-white shadow-sm shadow-black/5">
            <Image
              source={require("../public/hermes_logo.webp")}
              style={LOGO_SIZE}
              contentFit="contain"
              accessibilityLabel="Hermes logo"
            />
          </View>
          <Text variant="h1" className="text-3xl">
            Sign in
          </Text>
          <Text variant="muted" className="text-center">
            Enter your email and we'll send you a sign-in code.
          </Text>
        </View>

        <View className="gap-4">
          <View className="gap-1.5">
            <Label
              nativeID="email-label"
              htmlFor="email"
              onPress={() => emailInput.current?.focus()}
            >
              Email
            </Label>
            <Input
              ref={emailInput}
              id="email"
              aria-labelledby="email-label"
              className="h-12 rounded-lg sm:h-12"
              value={email}
              onChangeText={setEmail}
              placeholder="you@example.com"
              inputMode="email"
              autoCapitalize="none"
              autoCorrect={false}
              autoComplete="email"
              textContentType="emailAddress"
              returnKeyType="go"
              submitBehavior="submit"
              onSubmitEditing={onSubmit}
              accessibilityLabel="Email address"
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
            onPress={onSubmit}
            disabled={!ready}
            aria-busy={busy}
          >
            {busy ? (
              <ActivityIndicator className="text-primary-foreground" />
            ) : (
              <Text>Continue</Text>
            )}
          </Button>
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}

// expo-image takes no className. The logo is 1579x1326, so a little wider than tall.
const LOGO_SIZE = { width: 56, height: 47 };
