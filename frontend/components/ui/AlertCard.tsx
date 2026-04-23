/**
 * AlertCard — full alert card for the Alerts screen.
 *
 * Adapted from ThirdEye's AlertsPage row, restyled for ThirdEyeColors.
 * Shows severity badge, title, message, detected-objects chips, optional
 * frame thumbnail, timestamp, and acknowledge/dismiss action buttons.
 */
import React, { useMemo } from "react";
import { Image, Pressable, StyleSheet, Text, View } from "react-native";

import { BorderRadius, FontSize, Spacing } from "../../lib/constants";
import { useTheme } from "../../contexts/ThemeContext";
import type { Alert } from "../../lib/types";

interface Props {
  alert: Alert;
  onAcknowledge?: (id: string) => void;
  onDismiss?: (id: string) => void;
}

function formatTimestamp(ts: string): string {
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return d.toLocaleString();
}

export function AlertCard({ alert, onAcknowledge, onDismiss }: Props) {
  const { colors } = useTheme();

  const severityStyles = useMemo(() => {
    switch (alert.severity) {
      case "CRITICAL":
        return {
          bg: colors.criticalBg,
          border: colors.criticalBorder,
          text: colors.critical,
        };
      case "WARNING":
        return {
          bg: colors.warningBg,
          border: colors.border,
          text: colors.warning,
        };
      default:
        return {
          bg: colors.infoBg,
          border: colors.border,
          text: colors.info,
        };
    }
  }, [alert.severity, colors]);

  const thumbnailUri = alert.frame_base64
    ? `data:image/jpeg;base64,${alert.frame_base64}`
    : alert.frame_url || null;

  const unread = !alert.is_read;

  return (
    <View
      style={[
        styles.card,
        {
          backgroundColor: colors.background,
          borderColor: unread ? severityStyles.border : colors.border,
          borderLeftWidth: 4,
          borderLeftColor: severityStyles.text,
        },
      ]}
    >
      <View style={styles.headerRow}>
        <View
          style={[
            styles.severityBadge,
            {
              backgroundColor: severityStyles.bg,
              borderColor: severityStyles.border,
            },
          ]}
        >
          <Text style={[styles.severityText, { color: severityStyles.text }]}>
            {alert.severity}
          </Text>
        </View>
        <Text style={[styles.timestamp, { color: colors.textSecondary }]}>
          {formatTimestamp(alert.created_at)}
        </Text>
      </View>

      <Text style={[styles.title, { color: colors.text }]}>{alert.title}</Text>
      <Text style={[styles.message, { color: colors.textSecondary }]}>
        {alert.message}
      </Text>

      {thumbnailUri ? (
        <Image
          source={{ uri: thumbnailUri }}
          style={styles.thumbnail}
          resizeMode="cover"
        />
      ) : null}

      {alert.detected_objects && alert.detected_objects.length > 0 ? (
        <View style={styles.chipsRow}>
          {alert.detected_objects.map((obj, i) => (
            <View
              key={`${obj}-${i}`}
              style={[
                styles.chip,
                {
                  backgroundColor: colors.surfaceLight,
                  borderColor: colors.border,
                },
              ]}
            >
              <Text style={[styles.chipText, { color: colors.textSecondary }]}>
                {obj}
              </Text>
            </View>
          ))}
        </View>
      ) : null}

      <View style={styles.actionsRow}>
        {unread && onAcknowledge ? (
          <Pressable
            onPress={() => onAcknowledge(alert.id)}
            style={({ pressed }) => [
              styles.actionBtn,
              {
                backgroundColor: colors.primary,
                opacity: pressed ? 0.85 : 1,
              },
            ]}
          >
            <Text style={[styles.actionBtnText, { color: "#fff" }]}>
              Acknowledge
            </Text>
          </Pressable>
        ) : null}
        {onDismiss ? (
          <Pressable
            onPress={() => onDismiss(alert.id)}
            style={({ pressed }) => [
              styles.actionBtn,
              styles.actionBtnSecondary,
              {
                borderColor: colors.border,
                backgroundColor: colors.background,
                opacity: pressed ? 0.7 : 1,
              },
            ]}
          >
            <Text style={[styles.actionBtnText, { color: colors.textSecondary }]}>
              Dismiss
            </Text>
          </Pressable>
        ) : null}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    borderWidth: 1,
    borderRadius: BorderRadius.lg,
    padding: Spacing.lg,
    gap: Spacing.sm,
  },
  headerRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  severityBadge: {
    borderWidth: 1,
    borderRadius: BorderRadius.pill,
    paddingHorizontal: Spacing.sm,
    paddingVertical: 2,
  },
  severityText: {
    fontSize: FontSize.xs,
    fontWeight: "700",
    letterSpacing: 0.5,
  },
  timestamp: {
    fontSize: FontSize.xs,
    fontWeight: "500",
  },
  title: {
    fontSize: FontSize.lg,
    fontWeight: "700",
  },
  message: {
    fontSize: FontSize.sm,
    lineHeight: 20,
  },
  thumbnail: {
    width: "100%",
    aspectRatio: 16 / 9,
    borderRadius: BorderRadius.md,
    marginTop: Spacing.xs,
  },
  chipsRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: Spacing.xs,
  },
  chip: {
    borderWidth: 1,
    borderRadius: BorderRadius.pill,
    paddingHorizontal: Spacing.sm,
    paddingVertical: 3,
  },
  chipText: {
    fontSize: FontSize.xs,
    fontWeight: "500",
  },
  actionsRow: {
    flexDirection: "row",
    gap: Spacing.sm,
    marginTop: Spacing.xs,
  },
  actionBtn: {
    paddingHorizontal: Spacing.lg,
    paddingVertical: Spacing.sm,
    borderRadius: BorderRadius.md,
  },
  actionBtnSecondary: {
    borderWidth: 1,
  },
  actionBtnText: {
    fontSize: FontSize.sm,
    fontWeight: "600",
  },
});
