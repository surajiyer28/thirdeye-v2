/**
 * Alerts screen — filterable alert inbox.
 *
 * Adapted from ThirdEye's AlertsPage.tsx. Filter tabs: All / Critical /
 * Warning / Info. Each alert is rendered with AlertCard, which handles
 * acknowledge + dismiss actions. Live updates stream in via /ws/alerts
 * through useAlerts.
 */
import React, { useMemo, useState } from "react";
import {
  ActivityIndicator,
  FlatList,
  Pressable,
  RefreshControl,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { Ionicons } from "@expo/vector-icons";

import { AlertCard } from "../../components/ui/AlertCard";
import { useTheme } from "../../contexts/ThemeContext";
import { useAlerts } from "../../hooks/useAlerts";
import { useNotifications } from "../../hooks/useNotifications";
import { BorderRadius, FontSize, Spacing } from "../../lib/constants";
import type { AlertSeverity } from "../../lib/types";

type FilterValue = "all" | AlertSeverity;

const FILTERS: { value: FilterValue; label: string }[] = [
  { value: "all", label: "All" },
  { value: "CRITICAL", label: "Critical" },
  { value: "WARNING", label: "Warning" },
  { value: "INFO", label: "Info" },
];

export default function AlertsScreen() {
  const { colors } = useTheme();
  const [filter, setFilter] = useState<FilterValue>("all");

  const {
    alerts,
    unread,
    loading,
    refreshing,
    error,
    acknowledge,
    dismiss,
    clearAll,
    refetch,
  } = useAlerts();

  const {
    notifications,
    unread: notificationsUnread,
    dismiss: dismissNotification,
  } = useNotifications();

  const filtered = useMemo(() => {
    if (filter === "all") return alerts;
    return alerts.filter((a) => a.severity === filter);
  }, [alerts, filter]);

  const proactiveStrip = useMemo(
    () => notifications.filter((n) => !n.is_read).slice(0, 3),
    [notifications]
  );

  return (
    <View style={[styles.root, { backgroundColor: colors.background }]}>
      {/* Header */}
      <View style={[styles.header, { borderColor: colors.border }]}>
        <View style={{ flex: 1 }}>
          <Text style={[styles.title, { color: colors.text }]}>Alerts</Text>
          <Text style={[styles.subtitle, { color: colors.textSecondary }]}>
            {unread > 0 ? `${unread} unread` : "All caught up"}
          </Text>
        </View>
        {alerts.length > 0 ? (
          <Pressable
            onPress={clearAll}
            style={({ pressed }) => [
              styles.clearBtn,
              {
                backgroundColor: colors.surface,
                borderColor: colors.border,
                opacity: pressed ? 0.7 : 1,
              },
            ]}
          >
            <Ionicons name="trash-outline" size={14} color={colors.critical} />
            <Text style={[styles.clearBtnText, { color: colors.critical }]}>
              Clear all
            </Text>
          </Pressable>
        ) : null}
      </View>

      {/* Filter tabs */}
      <View style={styles.filterRow}>
        {FILTERS.map((f) => {
          const active = filter === f.value;
          return (
            <Pressable
              key={f.value}
              onPress={() => setFilter(f.value)}
              style={[
                styles.filterTab,
                {
                  backgroundColor: active ? colors.primary : colors.surface,
                  borderColor: active ? colors.primary : colors.border,
                },
              ]}
            >
              <Text
                style={[
                  styles.filterText,
                  { color: active ? "#fff" : colors.textSecondary },
                ]}
              >
                {f.label}
              </Text>
            </Pressable>
          );
        })}
      </View>

      {proactiveStrip.length > 0 ? (
        <View style={styles.notifStrip}>
          {proactiveStrip.map((n) => (
            <Pressable
              key={n.id}
              onPress={() => void dismissNotification(n.id)}
              style={({ pressed }) => [
                styles.notifCard,
                {
                  backgroundColor: colors.infoBg,
                  borderColor: colors.primary,
                  opacity: pressed ? 0.7 : 1,
                },
              ]}
            >
              <Ionicons
                name="sparkles-outline"
                size={14}
                color={colors.primary}
                style={{ marginRight: Spacing.xs }}
              />
              <Text
                style={[styles.notifText, { color: colors.text }]}
                numberOfLines={2}
              >
                {n.message}
              </Text>
            </Pressable>
          ))}
          {notificationsUnread > proactiveStrip.length ? (
            <Text
              style={[styles.notifMore, { color: colors.textSecondary }]}
            >
              + {notificationsUnread - proactiveStrip.length} more
            </Text>
          ) : null}
        </View>
      ) : null}

      {error ? (
        <Text style={[styles.errorText, { color: colors.critical }]}>{error}</Text>
      ) : null}

      {loading && alerts.length === 0 ? (
        <View style={styles.loadingBox}>
          <ActivityIndicator color={colors.primary} />
        </View>
      ) : (
        <FlatList
          data={filtered}
          keyExtractor={(a) => a.id}
          renderItem={({ item }) => (
            <AlertCard
              alert={item}
              onAcknowledge={acknowledge}
              onDismiss={dismiss}
            />
          )}
          contentContainerStyle={{
            padding: Spacing.lg,
            gap: Spacing.md,
            paddingBottom: Spacing.xxl,
          }}
          refreshControl={
            <RefreshControl refreshing={refreshing} onRefresh={refetch} />
          }
          ListEmptyComponent={
            <View
              style={[
                styles.emptyBox,
                { borderColor: colors.border, backgroundColor: colors.surface },
              ]}
            >
              <Ionicons
                name="notifications-outline"
                size={32}
                color={colors.textMuted}
              />
              <Text style={[styles.emptyTitle, { color: colors.text }]}>
                {filter === "all"
                  ? "No alerts yet"
                  : `No ${filter.toLowerCase()} alerts`}
              </Text>
              <Text style={[styles.emptySub, { color: colors.textSecondary }]}>
                Monitoring alerts and system notifications will appear here.
              </Text>
            </View>
          }
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1 },
  header: {
    flexDirection: "row",
    alignItems: "center",
    gap: Spacing.md,
    padding: Spacing.lg,
    borderBottomWidth: 1,
  },
  title: { fontSize: FontSize.xl, fontWeight: "700" },
  subtitle: { fontSize: FontSize.sm, marginTop: 2 },
  clearBtn: {
    flexDirection: "row",
    alignItems: "center",
    gap: Spacing.xs,
    paddingHorizontal: Spacing.md,
    paddingVertical: Spacing.xs,
    borderRadius: BorderRadius.md,
    borderWidth: 1,
  },
  clearBtnText: { fontSize: FontSize.xs, fontWeight: "600" },
  filterRow: {
    flexDirection: "row",
    gap: Spacing.xs,
    paddingHorizontal: Spacing.lg,
    paddingTop: Spacing.md,
  },
  filterTab: {
    paddingHorizontal: Spacing.md,
    paddingVertical: Spacing.xs,
    borderRadius: BorderRadius.pill,
    borderWidth: 1,
  },
  filterText: { fontSize: FontSize.sm, fontWeight: "600" },
  errorText: {
    paddingHorizontal: Spacing.lg,
    paddingTop: Spacing.sm,
    fontSize: FontSize.sm,
  },
  loadingBox: {
    padding: Spacing.xxl,
    alignItems: "center",
  },
  emptyBox: {
    borderWidth: 1,
    borderRadius: BorderRadius.lg,
    padding: Spacing.xxl,
    alignItems: "center",
    gap: Spacing.sm,
  },
  emptyTitle: { fontSize: FontSize.lg, fontWeight: "700" },
  emptySub: { fontSize: FontSize.sm, textAlign: "center" },
  notifStrip: {
    paddingHorizontal: Spacing.lg,
    paddingTop: Spacing.md,
    gap: Spacing.xs,
  },
  notifCard: {
    flexDirection: "row",
    alignItems: "center",
    borderWidth: 1,
    borderRadius: BorderRadius.md,
    paddingHorizontal: Spacing.md,
    paddingVertical: Spacing.sm,
  },
  notifText: { flex: 1, fontSize: FontSize.sm },
  notifMore: { fontSize: FontSize.xs, paddingHorizontal: Spacing.xs },
});
