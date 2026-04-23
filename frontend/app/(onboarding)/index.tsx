/** Onboarding welcome screen. */
import React from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import { useRouter } from "expo-router";
import { Ionicons } from "@expo/vector-icons";

import { useTheme } from "../../contexts/ThemeContext";
import { FontSize, Spacing } from "../../lib/constants";

export default function Welcome() {
  const router = useRouter();
  const { colors } = useTheme();

  return (
    <View style={[styles.container, { backgroundColor: colors.background }]}>
      <View style={styles.hero}>
        <Ionicons name="eye" size={72} color={colors.primary} />
        <Text style={[styles.title, { color: colors.text }]}>Third Eye</Text>
        <Text style={[styles.subtitle, { color: colors.primary }]}>
          Ambient intelligence, always watching
        </Text>
      </View>

      <View style={styles.body}>
        <Text style={[styles.description, { color: colors.textSecondary }]}>
          Third Eye is a persistent set of eyes across your cameras, phone, and
          smart glasses. It sees, reasons, and alerts you the moment something
          matters.
        </Text>
        <Text style={[styles.tagline, { color: colors.textMuted }]}>
          Zero effort. Total privacy.
        </Text>
      </View>

      <Pressable
        style={[styles.button, { backgroundColor: colors.primary }]}
        onPress={() => router.push("/(onboarding)/permissions")}
      >
        <Text style={styles.buttonText}>Get started</Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    justifyContent: "center",
    alignItems: "center",
    padding: Spacing.xxl,
  },
  hero: { alignItems: "center", gap: Spacing.md },
  title: {
    fontSize: FontSize.title,
    fontWeight: "800",
    marginTop: Spacing.lg,
  },
  subtitle: { fontSize: FontSize.lg, fontWeight: "500" },
  body: {
    alignItems: "center",
    marginTop: Spacing.xxl * 2,
    gap: Spacing.lg,
    maxWidth: 520,
  },
  description: {
    fontSize: FontSize.lg,
    textAlign: "center",
    lineHeight: 26,
  },
  tagline: { fontSize: FontSize.md },
  button: {
    borderRadius: 14,
    paddingVertical: Spacing.lg,
    paddingHorizontal: Spacing.xxl * 2,
    marginTop: Spacing.xxl * 2,
  },
  buttonText: { color: "#fff", fontSize: FontSize.lg, fontWeight: "700" },
});
