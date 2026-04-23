/**
 * Email verification screen.
 *
 * Two entry points:
 *   - /verify-email?email=...             — instructions after signup.
 *   - /verify-email?token=...             — user clicked the email link.
 *     In this case we auto-submit the token and show success/failure.
 */
import React, { useCallback, useEffect, useState } from "react";
import {
  ActivityIndicator,
  Pressable,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { router, useLocalSearchParams } from "expo-router";
import { Ionicons } from "@expo/vector-icons";

import { useAuth } from "../contexts/AuthContext";
import { useTheme } from "../contexts/ThemeContext";
import { FontSize, Spacing } from "../lib/constants";

type Status = "idle" | "verifying" | "success" | "failed";

export default function VerifyEmailScreen() {
  const { colors } = useTheme();
  const { verifyEmail, resendVerification } = useAuth();
  const params = useLocalSearchParams<{ token?: string; email?: string }>();

  const [status, setStatus] = useState<Status>("idle");
  const [resending, setResending] = useState(false);
  const [resendMsg, setResendMsg] = useState<string | null>(null);

  useEffect(() => {
    const token = params.token;
    if (!token) return;
    setStatus("verifying");
    (async () => {
      const ok = await verifyEmail(String(token));
      setStatus(ok ? "success" : "failed");
    })();
  }, [params.token, verifyEmail]);

  const onResend = useCallback(async () => {
    if (!params.email) return;
    setResending(true);
    setResendMsg(null);
    try {
      await resendVerification(String(params.email));
      setResendMsg("Verification email sent.");
    } catch {
      setResendMsg("Could not resend. Try again in a moment.");
    } finally {
      setResending(false);
    }
  }, [params.email, resendVerification]);

  const icon: React.ComponentProps<typeof Ionicons>["name"] =
    status === "success"
      ? "checkmark-circle"
      : status === "failed"
      ? "close-circle"
      : "mail-outline";

  const iconColor =
    status === "success"
      ? colors.success
      : status === "failed"
      ? colors.error
      : colors.primary;

  return (
    <View style={[styles.root, { backgroundColor: colors.background }]}>
      <View style={styles.card}>
        <View style={styles.iconRow}>
          {status === "verifying" ? (
            <ActivityIndicator color={colors.primary} size="large" />
          ) : (
            <Ionicons name={icon} size={56} color={iconColor} />
          )}
        </View>

        {status === "success" ? (
          <>
            <Text style={[styles.title, { color: colors.text }]}>
              Email verified
            </Text>
            <Text style={[styles.body, { color: colors.textSecondary }]}>
              Your account is active. Sign in to continue.
            </Text>
            <Pressable
              onPress={() => router.replace("/login")}
              style={[styles.button, { backgroundColor: colors.primary }]}
            >
              <Text style={styles.buttonText}>Go to sign in</Text>
            </Pressable>
          </>
        ) : status === "failed" ? (
          <>
            <Text style={[styles.title, { color: colors.text }]}>
              Verification failed
            </Text>
            <Text style={[styles.body, { color: colors.textSecondary }]}>
              The link may have expired. Request a new one from the login screen.
            </Text>
            <Pressable
              onPress={() => router.replace("/login")}
              style={[styles.button, { backgroundColor: colors.primary }]}
            >
              <Text style={styles.buttonText}>Back to sign in</Text>
            </Pressable>
          </>
        ) : status === "verifying" ? (
          <Text style={[styles.title, { color: colors.text }]}>
            Verifying your email…
          </Text>
        ) : (
          <>
            <Text style={[styles.title, { color: colors.text }]}>
              Check your inbox
            </Text>
            <Text style={[styles.body, { color: colors.textSecondary }]}>
              We sent a verification link
              {params.email ? ` to ${params.email}` : ""}. Click the link to
              activate your account.
            </Text>

            {params.email ? (
              <Pressable
                onPress={onResend}
                disabled={resending}
                style={[
                  styles.button,
                  { backgroundColor: colors.primary },
                  resending && { opacity: 0.6 },
                ]}
              >
                {resending ? (
                  <ActivityIndicator color="#fff" />
                ) : (
                  <Text style={styles.buttonText}>Resend email</Text>
                )}
              </Pressable>
            ) : null}

            {resendMsg ? (
              <Text
                style={[styles.body, { color: colors.textSecondary, marginTop: Spacing.md }]}
              >
                {resendMsg}
              </Text>
            ) : null}

            <Pressable
              onPress={() => router.replace("/login")}
              style={[
                styles.button,
                styles.secondaryButton,
                { borderColor: colors.border },
              ]}
            >
              <Text style={[styles.secondaryButtonText, { color: colors.text }]}>
                Back to sign in
              </Text>
            </Pressable>
          </>
        )}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
    padding: Spacing.xl,
  },
  card: { width: "100%", maxWidth: 420, alignItems: "center" },
  iconRow: { marginBottom: Spacing.lg },
  title: {
    fontSize: FontSize.xxl,
    fontWeight: "700",
    textAlign: "center",
  },
  body: {
    marginTop: Spacing.md,
    fontSize: FontSize.md,
    lineHeight: 22,
    textAlign: "center",
  },
  button: {
    marginTop: Spacing.xl,
    borderRadius: 12,
    paddingVertical: 14,
    paddingHorizontal: Spacing.xl,
    alignSelf: "stretch",
    alignItems: "center",
  },
  buttonText: { color: "#fff", fontSize: FontSize.md, fontWeight: "700" },
  secondaryButton: {
    backgroundColor: "transparent",
    borderWidth: 1,
    marginTop: Spacing.md,
  },
  secondaryButtonText: { fontSize: FontSize.md, fontWeight: "600" },
});
