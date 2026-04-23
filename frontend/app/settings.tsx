/**
 * Settings screen (plan §9.3) — combined from ThirdEye + RecallAI settings.
 *
 * Sections implemented in Phase 6:
 *   - Account (email, sign out)
 *   - Shortcuts to Live / Monitor / Alerts
 *   - Privacy — Quiet Hours (enable + start/end), Retention (casual_days,
 *     important_indefinite), Delete all data
 *   - About (version placeholder)
 *
 * Push/email per-severity notification toggles and the privacy-zones map UI
 * are deferred to a future phase (plan §13).
 */
import React, { useCallback, useState } from "react";
import {
  ActivityIndicator,
  Alert as RNAlert,
  Pressable,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TextInput,
  View,
} from "react-native";
import { router } from "expo-router";
import { Ionicons } from "@expo/vector-icons";

import { useAuth } from "../contexts/AuthContext";
import { useTheme } from "../contexts/ThemeContext";
import { useApi } from "../hooks/useApi";
import * as api from "../lib/api";
import { BorderRadius, FontSize, Spacing } from "../lib/constants";
import type { QuietHoursSettings, RetentionPolicy } from "../lib/types";

const HHMM = /^\d{2}:\d{2}$/;

export default function SettingsScreen() {
  const { colors } = useTheme();
  const { user, logout } = useAuth();

  // Quiet hours returns `null` for users who've never configured a window;
  // treat that as "unset" and render the editor with safe defaults so the
  // first-save path isn't gated behind an error state.
  const quietApi = useApi<QuietHoursSettings | null>(
    () => api.getQuietHours(),
    []
  );
  const retentionApi = useApi<RetentionPolicy>(() => api.getRetention(), []);
  const quietInitial: QuietHoursSettings = quietApi.data ?? {
    enabled: false,
    start: "22:00",
    end: "07:00",
  };

  return (
    <ScrollView
      style={[styles.root, { backgroundColor: colors.background }]}
      contentContainerStyle={styles.content}
    >
      <Text style={[styles.title, { color: colors.text }]}>Settings</Text>

      {/* Account */}
      <Section title="Account">
        <InfoRow
          icon="person-circle-outline"
          label="Signed in as"
          value={user?.email ?? "—"}
        />
        <ActionRow
          icon="log-out-outline"
          label="Sign out"
          tone="danger"
          onPress={async () => {
            await logout();
            router.replace("/login");
          }}
        />
      </Section>

      {/* Shortcuts */}
      <Section title="Workspace">
        <ActionRow
          icon="videocam-outline"
          label="Cameras & live feed"
          onPress={() => router.push("/(tabs)/live")}
        />
        <ActionRow
          icon="eye-outline"
          label="Monitoring tasks"
          onPress={() => router.push("/(tabs)/monitor")}
        />
        <ActionRow
          icon="notifications-outline"
          label="Alerts"
          onPress={() => router.push("/(tabs)/alerts")}
        />
      </Section>

      {/* Quiet hours */}
      <Section title="Quiet hours">
        {quietApi.loading && !quietApi.data ? (
          <ActivityIndicator color={colors.primary} />
        ) : quietApi.error ? (
          <Text style={{ color: colors.textMuted }}>
            Could not load settings.
          </Text>
        ) : (
          <QuietHoursEditor
            initial={quietInitial}
            onSaved={() => quietApi.refetch()}
          />
        )}
      </Section>

      {/* Retention */}
      <Section title="Retention">
        {retentionApi.loading ? (
          <ActivityIndicator color={colors.primary} />
        ) : retentionApi.data ? (
          <RetentionEditor
            initial={retentionApi.data}
            onSaved={() => retentionApi.refetch()}
          />
        ) : (
          <Text style={{ color: colors.textMuted }}>
            Could not load settings.
          </Text>
        )}
      </Section>

      {/* Danger zone */}
      <Section title="Danger zone">
        <ActionRow
          icon="trash-outline"
          label="Delete all my data"
          tone="danger"
          onPress={() =>
            RNAlert.alert(
              "Delete all data?",
              "This will permanently remove every memory, alert and monitoring task for your account. This cannot be undone.",
              [
                { text: "Cancel", style: "cancel" },
                {
                  text: "Delete everything",
                  style: "destructive",
                  onPress: async () => {
                    try {
                      await api.deleteAllData();
                      await logout();
                      router.replace("/login");
                    } catch (e) {
                      RNAlert.alert(
                        "Failed",
                        e instanceof Error ? e.message : "Please try again."
                      );
                    }
                  },
                },
              ]
            )
          }
        />
      </Section>

      {/* About */}
      <Section title="About">
        <InfoRow icon="information-circle-outline" label="Version" value="0.6.0" />
      </Section>
    </ScrollView>
  );
}

// ---------------------------------------------------------------------------
// Subcomponents
// ---------------------------------------------------------------------------

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  const { colors } = useTheme();
  return (
    <View style={styles.section}>
      <Text style={[styles.sectionTitle, { color: colors.textSecondary }]}>
        {title}
      </Text>
      <View
        style={[
          styles.card,
          { backgroundColor: colors.surface, borderColor: colors.border },
        ]}
      >
        {children}
      </View>
    </View>
  );
}

function InfoRow({
  icon,
  label,
  value,
}: {
  icon: keyof typeof Ionicons.glyphMap;
  label: string;
  value: string;
}) {
  const { colors } = useTheme();
  return (
    <View style={styles.row}>
      <Ionicons name={icon} size={20} color={colors.primary} />
      <View style={{ flex: 1 }}>
        <Text style={[styles.rowLabel, { color: colors.text }]}>{label}</Text>
        <Text
          style={[styles.rowValue, { color: colors.textSecondary }]}
          numberOfLines={1}
        >
          {value}
        </Text>
      </View>
    </View>
  );
}

function ActionRow({
  icon,
  label,
  tone = "default",
  onPress,
}: {
  icon: keyof typeof Ionicons.glyphMap;
  label: string;
  tone?: "default" | "danger";
  onPress: () => void;
}) {
  const { colors } = useTheme();
  const color = tone === "danger" ? colors.error : colors.text;
  return (
    <Pressable
      onPress={onPress}
      style={({ pressed }) => [
        styles.row,
        { borderTopColor: colors.border, opacity: pressed ? 0.6 : 1 },
      ]}
    >
      <Ionicons name={icon} size={20} color={color} />
      <Text style={[styles.rowLabel, { color, flex: 1 }]}>{label}</Text>
      <Ionicons name="chevron-forward" size={16} color={colors.textMuted} />
    </Pressable>
  );
}

function QuietHoursEditor({
  initial,
  onSaved,
}: {
  initial: QuietHoursSettings;
  onSaved: () => void;
}) {
  const { colors } = useTheme();
  const [enabled, setEnabled] = useState(initial.enabled);
  const [start, setStart] = useState(initial.start);
  const [end, setEnd] = useState(initial.end);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const handleSave = useCallback(async () => {
    setErr(null);
    if (enabled && (!HHMM.test(start) || !HHMM.test(end))) {
      setErr("Use HH:MM format (e.g. 22:00).");
      return;
    }
    setSaving(true);
    try {
      await api.setQuietHours({ enabled, start, end });
      onSaved();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to save");
    } finally {
      setSaving(false);
    }
  }, [enabled, start, end, onSaved]);

  return (
    <View>
      <View style={[styles.row, { borderTopWidth: 0 }]}>
        <Ionicons name="moon-outline" size={20} color={colors.primary} />
        <Text style={[styles.rowLabel, { flex: 1, color: colors.text }]}>
          Enable quiet hours
        </Text>
        <Switch value={enabled} onValueChange={setEnabled} />
      </View>
      <View style={[styles.inlineInputs, { borderTopColor: colors.border }]}>
        <View style={{ flex: 1 }}>
          <Text style={[styles.inlineLabel, { color: colors.textSecondary }]}>
            Start
          </Text>
          <TextInput
            value={start}
            onChangeText={setStart}
            placeholder="22:00"
            placeholderTextColor={colors.textMuted}
            editable={enabled}
            style={[
              styles.inlineInput,
              {
                color: colors.text,
                borderColor: colors.border,
                backgroundColor: colors.background,
                opacity: enabled ? 1 : 0.5,
              },
            ]}
          />
        </View>
        <View style={{ flex: 1 }}>
          <Text style={[styles.inlineLabel, { color: colors.textSecondary }]}>
            End
          </Text>
          <TextInput
            value={end}
            onChangeText={setEnd}
            placeholder="07:00"
            placeholderTextColor={colors.textMuted}
            editable={enabled}
            style={[
              styles.inlineInput,
              {
                color: colors.text,
                borderColor: colors.border,
                backgroundColor: colors.background,
                opacity: enabled ? 1 : 0.5,
              },
            ]}
          />
        </View>
      </View>
      {err ? (
        <Text style={[styles.errorText, { color: colors.critical }]}>{err}</Text>
      ) : null}
      <Pressable
        onPress={handleSave}
        disabled={saving}
        style={({ pressed }) => [
          styles.saveBtn,
          {
            backgroundColor: colors.primary,
            opacity: saving ? 0.7 : pressed ? 0.85 : 1,
          },
        ]}
      >
        <Text style={styles.saveBtnText}>
          {saving ? "Saving…" : "Save quiet hours"}
        </Text>
      </Pressable>
    </View>
  );
}

function RetentionEditor({
  initial,
  onSaved,
}: {
  initial: RetentionPolicy;
  onSaved: () => void;
}) {
  const { colors } = useTheme();
  const [days, setDays] = useState(String(initial.casual_days));
  const [important, setImportant] = useState(initial.never_delete_tier1);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const handleSave = useCallback(async () => {
    setErr(null);
    const parsed = Number.parseInt(days, 10);
    if (!Number.isFinite(parsed) || parsed < 1) {
      setErr("Enter a whole number of days ≥ 1.");
      return;
    }
    setSaving(true);
    try {
      // Keep important_days untouched (no UI yet) and send the full shape
      // the backend expects — the W6 audit rule: never POST a partial body
      // when the server Pydantic model uses defaults (it would silently
      // overwrite unrelated fields with the schema defaults).
      await api.setRetention({
        casual_days: parsed,
        important_days: initial.important_days,
        never_delete_tier1: important,
      });
      onSaved();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to save");
    } finally {
      setSaving(false);
    }
  }, [days, important, onSaved]);

  return (
    <View>
      <View style={[styles.row, { borderTopWidth: 0 }]}>
        <Ionicons name="time-outline" size={20} color={colors.primary} />
        <Text style={[styles.rowLabel, { flex: 1, color: colors.text }]}>
          Casual memory retention (days)
        </Text>
        <TextInput
          value={days}
          onChangeText={setDays}
          keyboardType="number-pad"
          style={[
            styles.smallInput,
            {
              color: colors.text,
              borderColor: colors.border,
              backgroundColor: colors.background,
            },
          ]}
        />
      </View>
      <View style={[styles.row, { borderTopColor: colors.border }]}>
        <Ionicons name="star-outline" size={20} color={colors.primary} />
        <Text style={[styles.rowLabel, { flex: 1, color: colors.text }]}>
          Keep important memories forever
        </Text>
        <Switch value={important} onValueChange={setImportant} />
      </View>
      {err ? (
        <Text style={[styles.errorText, { color: colors.critical }]}>{err}</Text>
      ) : null}
      <Pressable
        onPress={handleSave}
        disabled={saving}
        style={({ pressed }) => [
          styles.saveBtn,
          {
            backgroundColor: colors.primary,
            opacity: saving ? 0.7 : pressed ? 0.85 : 1,
          },
        ]}
      >
        <Text style={styles.saveBtnText}>
          {saving ? "Saving…" : "Save retention"}
        </Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1 },
  content: { padding: Spacing.xl, paddingBottom: Spacing.xxl * 2, gap: Spacing.lg },
  title: { fontSize: FontSize.xxl, fontWeight: "700" },
  section: { gap: Spacing.sm },
  sectionTitle: {
    fontSize: FontSize.xs,
    fontWeight: "700",
    letterSpacing: 0.5,
    textTransform: "uppercase",
  },
  card: {
    borderWidth: 1,
    borderRadius: BorderRadius.lg,
    overflow: "hidden",
  },
  row: {
    flexDirection: "row",
    alignItems: "center",
    gap: Spacing.md,
    padding: Spacing.lg,
    borderTopWidth: 1,
    borderTopColor: "transparent",
  },
  rowLabel: { fontSize: FontSize.md, fontWeight: "600" },
  rowValue: { fontSize: FontSize.sm, marginTop: 2 },
  inlineInputs: {
    flexDirection: "row",
    gap: Spacing.md,
    paddingHorizontal: Spacing.lg,
    paddingVertical: Spacing.md,
    borderTopWidth: 1,
  },
  inlineLabel: {
    fontSize: FontSize.xs,
    fontWeight: "600",
    textTransform: "uppercase",
    letterSpacing: 0.5,
    marginBottom: Spacing.xs,
  },
  inlineInput: {
    borderWidth: 1,
    borderRadius: BorderRadius.md,
    paddingHorizontal: Spacing.md,
    paddingVertical: Spacing.sm,
    fontSize: FontSize.md,
  },
  smallInput: {
    borderWidth: 1,
    borderRadius: BorderRadius.md,
    paddingHorizontal: Spacing.sm,
    paddingVertical: Spacing.xs,
    fontSize: FontSize.md,
    width: 70,
    textAlign: "center",
  },
  errorText: {
    fontSize: FontSize.sm,
    paddingHorizontal: Spacing.lg,
    paddingTop: Spacing.xs,
  },
  saveBtn: {
    marginHorizontal: Spacing.lg,
    marginVertical: Spacing.md,
    paddingVertical: Spacing.sm,
    borderRadius: BorderRadius.md,
    alignItems: "center",
  },
  saveBtnText: { color: "#fff", fontWeight: "700", fontSize: FontSize.sm },
});
