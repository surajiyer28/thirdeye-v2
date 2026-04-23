/**
 * CaptureStatusBadge — coloured dot + label for the current live-capture
 * status. Adapted from recall-ai/mobile/components/CaptureStatusBadge.tsx with
 * ThirdEye colors + ThirdEye status vocabulary.
 */
import React from "react";
import { StyleSheet, Text, View } from "react-native";

import { useTheme } from "../contexts/ThemeContext";
import { FontSize, Spacing } from "../lib/constants";

type CaptureStatus =
  | "live"
  | "active"
  | "paused"
  | "privacy_zone"
  | "quiet_hours"
  | "offline";

export function CaptureStatusBadge({ status }: { status: CaptureStatus | string }) {
  const { colors } = useTheme();

  const STATUS_CONFIG: Record<
    string,
    { color: string; label: string }
  > = {
    live: { color: colors.live, label: "Live" },
    active: { color: colors.success, label: "Active" },
    paused: { color: colors.warning, label: "Paused" },
    privacy_zone: { color: colors.error, label: "Privacy Zone" },
    quiet_hours: { color: colors.textMuted, label: "Quiet Hours" },
    offline: { color: colors.textMuted, label: "Offline" },
  };

  const cfg = STATUS_CONFIG[status] ?? STATUS_CONFIG.offline;
  return (
    <View style={styles.row}>
      <View style={[styles.dot, { backgroundColor: cfg.color }]} />
      <Text style={[styles.label, { color: colors.text }]}>{cfg.label}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: "row", alignItems: "center", gap: Spacing.sm },
  dot: { width: 10, height: 10, borderRadius: 5 },
  label: { fontSize: FontSize.md, fontWeight: "600" },
});
