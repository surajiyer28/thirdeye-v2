/**
 * Timeline screen — day-grouped memory feed.
 *
 * Adapted from recall-ai/mobile/app/(tabs)/timeline.tsx, restyled for
 * ThirdEyeColors and reshaped to match v2's `/timeline?days=N` contract
 * (which returns `TimelineDay[]` already grouped by day, not a single-day
 * payload keyed by date).
 */
import React, { useMemo } from "react";
import {
  ActivityIndicator,
  FlatList,
  Pressable,
  RefreshControl,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { useRouter } from "expo-router";
import { Ionicons } from "@expo/vector-icons";

import { StatTile } from "../../components/ui/StatTile";
import { useTheme } from "../../contexts/ThemeContext";
import { useApi } from "../../hooks/useApi";
import * as api from "../../lib/api";
import { BorderRadius, FontSize, Spacing } from "../../lib/constants";
import type { TimelineDay, TimelineEntry } from "../../lib/types";

type Row =
  | { kind: "header"; date: string; label: string }
  | { kind: "entry"; entry: TimelineEntry; date: string };

function toDateStr(d: Date) {
  return d.toISOString().slice(0, 10);
}

function formatDayLabel(iso: string): string {
  const today = toDateStr(new Date());
  if (iso === today) return "Today";
  const yesterday = new Date();
  yesterday.setDate(yesterday.getDate() - 1);
  if (iso === toDateStr(yesterday)) return "Yesterday";
  const d = new Date(`${iso}T00:00:00`);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(undefined, {
    weekday: "short",
    month: "short",
    day: "numeric",
  });
}

export default function TimelineScreen() {
  const router = useRouter();
  const { colors } = useTheme();

  const timeline = useApi<TimelineDay[]>(() => api.getTimeline(14), [], {
    pollingIntervalMs: 30_000,
  });
  const stats = useApi(() => api.getTimelineStats(), [], {
    pollingIntervalMs: 30_000,
  });

  const rows: Row[] = useMemo(() => {
    const list: Row[] = [];
    for (const day of timeline.data ?? []) {
      list.push({ kind: "header", date: day.date, label: formatDayLabel(day.date) });
      for (const entry of day.entries) {
        list.push({ kind: "entry", entry, date: day.date });
      }
    }
    return list;
  }, [timeline.data]);

  return (
    <View style={[styles.root, { backgroundColor: colors.background }]}>
      {stats.data ? (
        <View style={styles.statsRow}>
          <StatTile
            value={stats.data.memories_today}
            label="Today"
            accent="primary"
          />
          <StatTile
            value={stats.data.memories_this_week}
            label="This week"
            accent="success"
          />
          <StatTile
            value={stats.data.total_memories}
            label="Total"
            accent="primary"
          />
        </View>
      ) : null}

      {timeline.loading && !timeline.data ? (
        <View style={styles.loadingBox}>
          <ActivityIndicator color={colors.primary} />
        </View>
      ) : (
        <FlatList
          data={rows}
          keyExtractor={(row) =>
            row.kind === "header" ? `h-${row.date}` : `e-${row.entry.id}`
          }
          renderItem={({ item }) =>
            item.kind === "header" ? (
              <DayHeader label={item.label} />
            ) : (
              <TimelineRow
                entry={item.entry}
                onPress={() => router.push(`/memory/${item.entry.id}`)}
              />
            )
          }
          contentContainerStyle={{
            padding: Spacing.lg,
            gap: Spacing.sm,
            paddingBottom: Spacing.xxl,
          }}
          refreshControl={
            <RefreshControl
              refreshing={timeline.refreshing}
              onRefresh={timeline.refetch}
            />
          }
          ListEmptyComponent={
            <View
              style={[
                styles.emptyBox,
                { borderColor: colors.border, backgroundColor: colors.surface },
              ]}
            >
              <Ionicons name="time-outline" size={32} color={colors.textMuted} />
              <Text style={[styles.emptyTitle, { color: colors.text }]}>
                No memories yet
              </Text>
              <Text style={[styles.emptySub, { color: colors.textSecondary }]}>
                Recorded captures from the last 14 days will appear here.
              </Text>
            </View>
          }
        />
      )}
    </View>
  );
}

function DayHeader({ label }: { label: string }) {
  const { colors } = useTheme();
  return (
    <View style={styles.dayHeader}>
      <Text style={[styles.dayHeaderText, { color: colors.textSecondary }]}>
        {label}
      </Text>
      <View style={[styles.dayHeaderLine, { backgroundColor: colors.border }]} />
    </View>
  );
}

function TimelineRow({
  entry,
  onPress,
}: {
  entry: TimelineEntry;
  onPress: () => void;
}) {
  const { colors } = useTheme();
  const time = new Date(entry.created_at).toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
  });

  return (
    <Pressable
      onPress={onPress}
      style={({ pressed }) => [
        styles.row,
        {
          backgroundColor: colors.surface,
          borderColor: colors.border,
          opacity: pressed ? 0.8 : 1,
        },
      ]}
    >
      <View style={styles.rowTimeCol}>
        <Text style={[styles.rowTime, { color: colors.textSecondary }]}>
          {time}
        </Text>
        {entry.tier ? (
          <Text style={[styles.rowTier, { color: colors.primary }]}>
            T{entry.tier}
          </Text>
        ) : null}
      </View>
      <View style={{ flex: 1 }}>
        <Text
          numberOfLines={2}
          style={[styles.rowSummary, { color: colors.text }]}
        >
          {entry.summary || "Untitled memory"}
        </Text>
        <Text style={[styles.rowMeta, { color: colors.textMuted }]}>
          {[entry.source_type, entry.place_name].filter(Boolean).join(" · ") ||
            "Memory"}
        </Text>
      </View>
      <Ionicons
        name="chevron-forward"
        size={18}
        color={colors.textMuted}
        style={{ marginLeft: Spacing.sm }}
      />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1 },
  statsRow: {
    flexDirection: "row",
    gap: Spacing.md,
    padding: Spacing.lg,
    paddingBottom: 0,
  },
  loadingBox: { padding: Spacing.xxl, alignItems: "center" },
  dayHeader: {
    flexDirection: "row",
    alignItems: "center",
    gap: Spacing.sm,
    paddingTop: Spacing.md,
    paddingBottom: Spacing.xs,
  },
  dayHeaderText: {
    fontSize: FontSize.xs,
    fontWeight: "700",
    letterSpacing: 0.5,
    textTransform: "uppercase",
  },
  dayHeaderLine: { flex: 1, height: 1 },
  row: {
    flexDirection: "row",
    alignItems: "center",
    gap: Spacing.sm,
    borderWidth: 1,
    borderRadius: BorderRadius.md,
    padding: Spacing.md,
  },
  rowTimeCol: { width: 52, alignItems: "flex-start", gap: 2 },
  rowTime: { fontSize: FontSize.xs, fontWeight: "600" },
  rowTier: { fontSize: FontSize.xs, fontWeight: "700" },
  rowSummary: { fontSize: FontSize.md, fontWeight: "600" },
  rowMeta: { fontSize: FontSize.xs, marginTop: 2 },
  emptyBox: {
    borderWidth: 1,
    borderRadius: BorderRadius.lg,
    padding: Spacing.xxl,
    alignItems: "center",
    gap: Spacing.sm,
    marginTop: Spacing.xl,
  },
  emptyTitle: { fontSize: FontSize.lg, fontWeight: "700" },
  emptySub: { fontSize: FontSize.sm, textAlign: "center" },
});
