/**
 * Login screen. On successful login redirects via root index.tsx logic —
 * i.e. to onboarding if not yet completed, otherwise to /(tabs)/chat.
 */
import React, { useCallback, useState } from "react";
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import { router, useRouter } from "expo-router";

import { useAuth } from "../contexts/AuthContext";
import { useTheme } from "../contexts/ThemeContext";
import { FontSize, Spacing } from "../lib/constants";

export default function LoginScreen() {
  const { colors } = useTheme();
  const { login, error, clearError } = useAuth();
  const routerHook = useRouter();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const onSubmit = useCallback(async () => {
    if (!email.trim() || !password) return;
    setSubmitting(true);
    try {
      await login(email.trim(), password);
      router.replace("/");
    } catch {
      // error already surfaced via AuthContext
    } finally {
      setSubmitting(false);
    }
  }, [email, password, login]);

  return (
    <KeyboardAvoidingView
      behavior={Platform.OS === "ios" ? "padding" : undefined}
      style={[styles.root, { backgroundColor: colors.background }]}
    >
      <View style={styles.card}>
        <Text style={[styles.title, { color: colors.text }]}>Sign in</Text>
        <Text style={[styles.subtitle, { color: colors.textSecondary }]}>
          Welcome back to Third Eye.
        </Text>

        <View style={{ gap: Spacing.md, marginTop: Spacing.xl }}>
          <TextInput
            value={email}
            onChangeText={(t) => {
              setEmail(t);
              if (error) clearError();
            }}
            placeholder="you@example.com"
            placeholderTextColor={colors.textMuted}
            autoCapitalize="none"
            autoCorrect={false}
            keyboardType="email-address"
            style={[
              styles.input,
              {
                color: colors.text,
                borderColor: colors.border,
                backgroundColor: colors.surface,
              },
            ]}
          />
          <TextInput
            value={password}
            onChangeText={(t) => {
              setPassword(t);
              if (error) clearError();
            }}
            placeholder="Password"
            placeholderTextColor={colors.textMuted}
            secureTextEntry
            style={[
              styles.input,
              {
                color: colors.text,
                borderColor: colors.border,
                backgroundColor: colors.surface,
              },
            ]}
          />
        </View>

        {error ? (
          <Text style={[styles.error, { color: colors.error }]}>{error}</Text>
        ) : null}

        <Pressable
          onPress={onSubmit}
          disabled={submitting}
          style={[
            styles.primaryButton,
            { backgroundColor: colors.primary },
            submitting && { opacity: 0.6 },
          ]}
        >
          {submitting ? (
            <ActivityIndicator color="#fff" />
          ) : (
            <Text style={styles.primaryButtonText}>Sign in</Text>
          )}
        </Pressable>

        <View style={styles.footer}>
          <Text style={[styles.footerText, { color: colors.textSecondary }]}>
            No account?
          </Text>
          <Pressable onPress={() => routerHook.push("/signup")}>
            <Text style={[styles.footerLink, { color: colors.primary }]}>
              Create one
            </Text>
          </Pressable>
        </View>
      </View>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
    padding: Spacing.xl,
  },
  card: {
    width: "100%",
    maxWidth: 400,
  },
  title: { fontSize: FontSize.xxl, fontWeight: "700" },
  subtitle: { fontSize: FontSize.md, marginTop: Spacing.xs },
  input: {
    borderWidth: 1,
    borderRadius: 10,
    paddingHorizontal: Spacing.md,
    paddingVertical: 12,
    fontSize: FontSize.md,
  },
  error: {
    marginTop: Spacing.md,
    fontSize: FontSize.sm,
  },
  primaryButton: {
    marginTop: Spacing.xl,
    borderRadius: 12,
    alignItems: "center",
    paddingVertical: 14,
  },
  primaryButtonText: {
    color: "#fff",
    fontSize: FontSize.md,
    fontWeight: "700",
  },
  footer: {
    flexDirection: "row",
    justifyContent: "center",
    gap: Spacing.xs,
    marginTop: Spacing.lg,
  },
  footerText: { fontSize: FontSize.sm },
  footerLink: { fontSize: FontSize.sm, fontWeight: "600" },
});
