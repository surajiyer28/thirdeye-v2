/**
 * Analytics — web-only stats dashboard.
 *
 * Pulls the system stats + timeline stats + alerts unread count and lays
 * them out with the shared StatTile component. Full charting (alert rate
 * over time, source uptime, etc.) is a Phase 7 concern.
 */
import React from "react";
import {
  ActivityIndicator,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";

import { StatTile } from "../../components/ui/StatTile";
import { useTheme } from "../../contexts/ThemeContext";
import { useApi } from "../../hooks/useApi";
import * as api from "../../lib/api";
import { BorderRadius, FontSize, Spacing } from "../../lib/constants";

export default function AnalyticsScreen() {
  const { colors } = useTheme();

  const systemApi = useApi(() => api.getSystemStats(), [], {
    pollingIntervalMs: 60_000,
  });
  const timelineApi = useApi(() => api.getTimelineStats(), [], {
    pollingIntervalMs: 60_000,
  });
  const unreadApi = useApi(() => api.getUnreadAlertCount(), [], {
    pollingIntervalMs: 30_000,
  });

  const loading =
    (systemApi.loading && !systemApi.data) ||
    (timelineApi.loading && !timelineApi.data);

  return (
    <ScrollView
      style={[styles.root, { backgroundColor: colors.background }]}
      contentContainerStyle={styles.content}
    >
      <View style={styles.header}>
        <Text style={[styles.title, { color: colors.text }]}>Analytics</Text>
        <Text style={[styles.subtitle, { color: colors.textSecondary }]}>
          Quick snapshot of your Third Eye workspace. Richer charts land in
          Phase 7.
        </Text>
      </View>

      {loading ? (
        <View style={styles.loadingBox}>
          <ActivityIndicator color={colors.primary} />
        </View>
      ) : (
        <>
          <View style={styles.grid}>
            <StatTile
              value={timelineApi.data?.total_memories ?? 0}
              label="Total memories"
              accent="primary"
              hint="All captures indexed"
            />
            <StatTile
              value={timelineApi.data?.memories_today ?? 0}
              label="Today"
              accent="success"
              hint="Captures in last 24h"
            />
            <StatTile
              value={timelineApi.data?.memories_this_week ?? 0}
              label="This week"
              accent="primary"
            />
            <StatTile
              value={unreadApi.data?.unread ?? 0}
              label="Unread alerts"
              accent={unreadApi.data?.unread ? "warning" : "success"}
            />
          </View>

          {timelineApi.data?.tier_breakdown ? (
            <View
              style={[
                styles.card,
                {
                  borderColor: colors.border,
                  backgroundColor: colors.surface,
                },
              ]}
            >
              <Text style={[styles.cardTitle, { color: colors.text }]}>
                Memories by tier
              </Text>
              {Object.entries(timelineApi.data.tier_breakdown).map(([tier, count]) => (
                <View key={tier} style={styles.breakdownRow}>
                  <Text style={[styles.breakdownLabel, { color: colors.textSecondary }]}>
                    Tier {tier}
                  </Text>
                  <Text style={[styles.breakdownValue, { color: colors.text }]}>
                    {count}
                  </Text>
                </View>
              ))}
            </View>
          ) : null}

          {systemApi.data ? (
            <View
              style={[
                styles.card,
                {
                  borderColor: colors.border,
                  backgroundColor: colors.surface,
                },
              ]}
            >
              <Text style={[styles.cardTitle, { color: colors.text }]}>
                System
              </Text>
              {Object.entries(systemApi.data).map(([k, v]) => (
                <View key={k} style={styles.breakdownRow}>
                  <Text style={[styles.breakdownLabel, { color: colors.textSecondary }]}>
                    {k.replace(/_/g, " ")}
                  </Text>
                  <Text style={[styles.breakdownValue, { color: colors.text }]}>
                    {String(v ?? "—")}
                  </Text>
                </View>
              ))}
            </View>
          ) : null}
        </>
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1 },
  content: { padding: Spacing.xl, gap: Spacing.lg, paddingBottom: Spacing.xxl * 2 },
  header: { gap: Spacing.xs },
  title: { fontSize: FontSize.xxl, fontWeight: "700" },
  subtitle: { fontSize: FontSize.md, lineHeight: 22 },
  loadingBox: { padding: Spacing.xxl, alignItems: "center" },
  grid: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: Spacing.md,
  },
  card: {
    borderWidth: 1,
    borderRadius: BorderRadius.lg,
    padding: Spacing.lg,
    gap: Spacing.sm,
  },
  cardTitle: { fontSize: FontSize.lg, fontWeight: "700" },
  breakdownRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    paddingVertical: Spacing.xs,
  },
  breakdownLabel: { fontSize: FontSize.sm, textTransform: "capitalize" },
  breakdownValue: { fontSize: FontSize.sm, fontWeight: "600" },
});
