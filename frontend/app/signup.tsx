/**
 * Signup screen.
 *
 * Backend flow: POST /auth/signup creates an inactive, unverified user and
 * sends a verification email. We redirect to /verify-email?email=... so the
 * user knows the next step.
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

export default function SignupScreen() {
  const { colors } = useTheme();
  const { signup, error, clearError } = useAuth();
  const routerHook = useRouter();

  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const onSubmit = useCallback(async () => {
    if (!email.trim() || !password) return;
    setSubmitting(true);
    try {
      await signup(email.trim(), password, fullName.trim() || undefined);
      router.replace({
        pathname: "/verify-email",
        params: { email: email.trim() },
      });
    } catch {
      // error shown via context
    } finally {
      setSubmitting(false);
    }
  }, [email, password, fullName, signup]);

  return (
    <KeyboardAvoidingView
      behavior={Platform.OS === "ios" ? "padding" : undefined}
      style={[styles.root, { backgroundColor: colors.background }]}
    >
      <View style={styles.card}>
        <Text style={[styles.title, { color: colors.text }]}>
          Create your account
        </Text>
        <Text style={[styles.subtitle, { color: colors.textSecondary }]}>
          Ambient intelligence for your cameras, phone, and glasses.
        </Text>

        <View style={{ gap: Spacing.md, marginTop: Spacing.xl }}>
          <TextInput
            value={fullName}
            onChangeText={setFullName}
            placeholder="Full name (optional)"
            placeholderTextColor={colors.textMuted}
            autoCapitalize="words"
            autoCorrect={false}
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
            placeholder="Password (min 8 chars)"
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
            <Text style={styles.primaryButtonText}>Create account</Text>
          )}
        </Pressable>

        <View style={styles.footer}>
          <Text style={[styles.footerText, { color: colors.textSecondary }]}>
            Have an account?
          </Text>
          <Pressable onPress={() => routerHook.push("/login")}>
            <Text style={[styles.footerLink, { color: colors.primary }]}>
              Sign in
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
  subtitle: {
    fontSize: FontSize.md,
    marginTop: Spacing.xs,
    lineHeight: 22,
  },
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
