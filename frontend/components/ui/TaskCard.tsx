/**
 * TaskCard — monitoring task card for the Monitor screen.
 *
 * Shows status dot + label, raw command, scope, persistence flag, last
 * triggered time, and (optionally) pause/delete action buttons.
 */
import React, { useMemo } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { BorderRadius, FontSize, Spacing } from "../../lib/constants";
import { useTheme } from "../../contexts/ThemeContext";
import type { MonitoringTask, Source } from "../../lib/types";

interface Props {
  task: MonitoringTask;
  sources?: Source[];
  onStop?: (id: string) => void;
  onDelete?: (id: string) => void;
}

function relativeTime(ts: string | null): string | null {
  if (!ts) return null;
  const then = Date.parse(ts);
  if (Number.isNaN(then)) return null;
  const delta = Math.max(0, Date.now() - then);
  if (delta < 60_000) return "just now";
  if (delta < 3_600_000) return `${Math.round(delta / 60_000)}m ago`;
  if (delta < 86_400_000) return `${Math.round(delta / 3_600_000)}h ago`;
  return `${Math.round(delta / 86_400_000)}d ago`;
}

export function TaskCard({ task, sources, onStop, onDelete }: Props) {
  const { colors } = useTheme();

  const statusStyle = useMemo(() => {
    switch (task.status) {
      case "active":
        return { label: "ACTIVE", color: colors.critical };
      case "paused":
        return { label: "PAUSED", color: colors.warning };
      case "completed":
        return { label: "COMPLETED", color: colors.success };
      case "stopped":
      default:
        return { label: "STOPPED", color: colors.textMuted };
    }
  }, [task.status, colors]);

  const scopeLabel = useMemo(() => {
    if (task.scope.type === "all") return "All sources";
    if (!task.scope.source_ids?.length) return "No sources";
    if (!sources) return `${task.scope.source_ids.length} sources`;
    const names = task.scope.source_ids
      .map((id) => sources.find((s) => s.id === id)?.name)
      .filter((n): n is string => Boolean(n));
    if (!names.length) return `${task.scope.source_ids.length} sources`;
    return names.join(", ");
  }, [task.scope, sources]);

  const lastTrig = relativeTime(task.last_alerted_at);

  return (
    <View
      style={[
        styles.card,
        {
          backgroundColor: colors.background,
          borderColor: colors.border,
        },
      ]}
    >
      <View style={styles.headerRow}>
        <View style={styles.statusWrap}>
          <View
            style={[styles.dot, { backgroundColor: statusStyle.color }]}
          />
          <Text style={[styles.statusLabel, { color: statusStyle.color }]}>
            {statusStyle.label}
          </Text>
        </View>
        <Text
          style={[styles.summary, { color: colors.text }]}
          numberOfLines={1}
        >
          {task.parsed_task?.understood_intent || task.raw_command}
        </Text>
      </View>

      <Text style={[styles.command, { color: colors.textSecondary }]} numberOfLines={3}>
        “{task.raw_command}”
      </Text>

      <View style={styles.metaRow}>
        <Text style={[styles.metaText, { color: colors.textSecondary }]}>
          Scope: {scopeLabel}
        </Text>
        <Text style={[styles.metaDot, { color: colors.textMuted }]}>·</Text>
        <Text style={[styles.metaText, { color: colors.textSecondary }]}>
          {task.is_persistent ? "Persistent" : "Session-only"}
        </Text>
      </View>

      <View style={styles.metaRow}>
        <Text style={[styles.metaText, { color: colors.textMuted }]}>
          Triggers: {task.trigger_count}
        </Text>
        {lastTrig ? (
          <>
            <Text style={[styles.metaDot, { color: colors.textMuted }]}>·</Text>
            <Text style={[styles.metaText, { color: colors.textMuted }]}>
              Last triggered {lastTrig}
            </Text>
          </>
        ) : null}
      </View>

      {(onStop || onDelete) && task.status !== "stopped" ? (
        <View style={styles.actions}>
          {onStop && task.status === "active" ? (
            <Pressable
              onPress={() => onStop(task.id)}
              style={({ pressed }) => [
                styles.actionBtn,
                {
                  backgroundColor: colors.surfaceLight,
                  borderColor: colors.border,
                  opacity: pressed ? 0.7 : 1,
                },
              ]}
            >
              <Text style={[styles.actionText, { color: colors.text }]}>
                Pause
              </Text>
            </Pressable>
          ) : null}
          {onDelete ? (
            <Pressable
              onPress={() => onDelete(task.id)}
              style={({ pressed }) => [
                styles.actionBtn,
                {
                  backgroundColor: colors.criticalBg,
                  borderColor: colors.criticalBorder,
                  opacity: pressed ? 0.7 : 1,
                },
              ]}
            >
              <Text style={[styles.actionText, { color: colors.critical }]}>
                Delete
              </Text>
            </Pressable>
          ) : null}
        </View>
      ) : null}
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
    gap: Spacing.sm,
  },
  statusWrap: {
    flexDirection: "row",
    alignItems: "center",
    gap: Spacing.xs,
  },
  dot: {
    width: 8,
    height: 8,
    borderRadius: 4,
  },
  statusLabel: {
    fontSize: FontSize.xs,
    fontWeight: "700",
    letterSpacing: 0.5,
  },
  summary: {
    flex: 1,
    fontSize: FontSize.md,
    fontWeight: "600",
  },
  command: {
    fontSize: FontSize.sm,
    fontStyle: "italic",
    lineHeight: 20,
  },
  metaRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: Spacing.xs,
    flexWrap: "wrap",
  },
  metaText: {
    fontSize: FontSize.xs,
    fontWeight: "500",
  },
  metaDot: {
    fontSize: FontSize.xs,
  },
  actions: {
    flexDirection: "row",
    gap: Spacing.sm,
    marginTop: Spacing.xs,
  },
  actionBtn: {
    paddingHorizontal: Spacing.md,
    paddingVertical: Spacing.xs,
    borderRadius: BorderRadius.md,
    borderWidth: 1,
  },
  actionText: {
    fontSize: FontSize.xs,
    fontWeight: "600",
  },
});
