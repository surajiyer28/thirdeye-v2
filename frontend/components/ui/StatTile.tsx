/**
 * StatTile — number + label tile used across dashboards (analytics, monitor
 * summary, etc). Plan §9.4.
 */
import React from "react";
import { StyleSheet, Text, View } from "react-native";

import { BorderRadius, FontSize, Spacing } from "../../lib/constants";
import { useTheme } from "../../contexts/ThemeContext";

interface Props {
  value: string | number;
  label: string;
  hint?: string;
  accent?: "primary" | "success" | "warning" | "critical";
}

export function StatTile({ value, label, hint, accent = "primary" }: Props) {
  const { colors } = useTheme();
  const accentColor = {
    primary: colors.primary,
    success: colors.success,
    warning: colors.warning,
    critical: colors.critical,
  }[accent];

  return (
    <View
      style={[
        styles.tile,
        {
          backgroundColor: colors.surface,
          borderColor: colors.border,
        },
      ]}
    >
      <Text style={[styles.value, { color: accentColor }]}>{value}</Text>
      <Text style={[styles.label, { color: colors.text }]}>{label}</Text>
      {hint ? (
        <Text style={[styles.hint, { color: colors.textSecondary }]}>{hint}</Text>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  tile: {
    flex: 1,
    minWidth: 140,
    borderWidth: 1,
    borderRadius: BorderRadius.lg,
    padding: Spacing.lg,
    gap: Spacing.xs,
  },
  value: {
    fontSize: FontSize.xxl,
    fontWeight: "700",
  },
  label: {
    fontSize: FontSize.sm,
    fontWeight: "600",
  },
  hint: {
    fontSize: FontSize.xs,
    fontWeight: "500",
  },
});
