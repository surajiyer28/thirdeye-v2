/**
 * Monitor screen — monitoring task list + create flow.
 *
 * Flow (plan §9.3):
 *   1. User types an NL command in the input field.
 *   2. POST /monitoring/tasks.
 *   3. Backend returns { task, confirmation, suggest_persistent, … }.
 *   4. If `suggest_persistent`, show a "Keep this running next time?" modal:
 *         [Yes, keep] → PATCH is_persistent=true
 *         [No, just this session] → leave as-is.
 *   5. Task appears in the list — live-updated via /ws/monitoring (useMonitoring).
 */
import React, { useCallback, useEffect, useState } from "react";
import {
  ActivityIndicator,
  FlatList,
  Modal,
  Pressable,
  RefreshControl,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import { Ionicons } from "@expo/vector-icons";

import { TaskCard } from "../../components/ui/TaskCard";
import { useTheme } from "../../contexts/ThemeContext";
import { useMonitoring } from "../../hooks/useMonitoring";
import * as api from "../../lib/api";
import { BorderRadius, FontSize, Spacing } from "../../lib/constants";
import type { MonitoringTaskCreateResponse, Source } from "../../lib/types";

export default function MonitorScreen() {
  const { colors } = useTheme();
  const {
    tasks,
    loading,
    refreshing,
    error,
    createTask,
    stopTask,
    deleteTask,
    refetch,
  } = useMonitoring();

  const [sources, setSources] = useState<Source[]>([]);
  const [input, setInput] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [submitErr, setSubmitErr] = useState<string | null>(null);
  const [pendingPersistence, setPendingPersistence] =
    useState<MonitoringTaskCreateResponse | null>(null);

  useEffect(() => {
    api.listSources().then(setSources).catch(() => setSources([]));
  }, []);

  const handleSubmit = useCallback(async () => {
    const command = input.trim();
    if (!command) return;
    setSubmitErr(null);
    setSubmitting(true);
    try {
      const res = await createTask({ command });
      setInput("");
      if (res.suggest_persistent) {
        setPendingPersistence(res);
      }
    } catch (e: unknown) {
      setSubmitErr(e instanceof Error ? e.message : "Failed to create task");
    } finally {
      setSubmitting(false);
    }
  }, [input, createTask]);

  const confirmPersistent = useCallback(async (keep: boolean) => {
    if (!pendingPersistence) return;
    const taskId = pendingPersistence.task.id;
    setPendingPersistence(null);
    if (keep) {
      try {
        await api.updateMonitoringTask(taskId, { is_persistent: true });
        await refetch();
      } catch {
        // Non-fatal — user can retry later.
      }
    }
  }, [pendingPersistence, refetch]);

  return (
    <View style={[styles.root, { backgroundColor: colors.background }]}>
      {/* Header */}
      <View style={[styles.header, { borderColor: colors.border }]}>
        <Text style={[styles.title, { color: colors.text }]}>Monitoring Tasks</Text>
        <Text style={[styles.subtitle, { color: colors.textSecondary }]}>
          {tasks.length} total · {tasks.filter((t) => t.status === "active").length} active
        </Text>
      </View>

      {/* New task input */}
      <View
        style={[
          styles.inputRow,
          { borderColor: colors.border, backgroundColor: colors.surface },
        ]}
      >
        <TextInput
          value={input}
          onChangeText={setInput}
          placeholder='e.g. "alert me if someone approaches the front door"'
          placeholderTextColor={colors.textMuted}
          style={[styles.input, { color: colors.text }]}
          multiline
        />
        <Pressable
          onPress={handleSubmit}
          disabled={!input.trim() || submitting}
          style={({ pressed }) => [
            styles.submitBtn,
            {
              backgroundColor: colors.primary,
              opacity: !input.trim() || submitting ? 0.5 : pressed ? 0.85 : 1,
            },
          ]}
        >
          {submitting ? (
            <ActivityIndicator size="small" color="#fff" />
          ) : (
            <Ionicons name="send" size={18} color="#fff" />
          )}
        </Pressable>
      </View>
      {submitErr ? (
        <Text style={[styles.errorText, { color: colors.critical }]}>{submitErr}</Text>
      ) : null}
      {error ? (
        <Text style={[styles.errorText, { color: colors.critical }]}>{error}</Text>
      ) : null}

      {/* List */}
      {loading && tasks.length === 0 ? (
        <View style={styles.loadingBox}>
          <ActivityIndicator color={colors.primary} />
        </View>
      ) : (
        <FlatList
          data={tasks}
          keyExtractor={(t) => t.id}
          renderItem={({ item }) => (
            <TaskCard
              task={item}
              sources={sources}
              onStop={stopTask}
              onDelete={deleteTask}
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
              <Ionicons name="eye-outline" size={32} color={colors.textMuted} />
              <Text style={[styles.emptyTitle, { color: colors.text }]}>
                No monitoring tasks
              </Text>
              <Text style={[styles.emptySub, { color: colors.textSecondary }]}>
                Describe what you want Third Eye to watch for in the field above.
              </Text>
            </View>
          }
        />
      )}

      {/* Persistence confirmation modal */}
      <Modal
        visible={!!pendingPersistence}
        transparent
        animationType="fade"
        onRequestClose={() => setPendingPersistence(null)}
      >
        <View style={styles.modalBackdrop}>
          <View
            style={[
              styles.modalCard,
              { backgroundColor: colors.background, borderColor: colors.border },
            ]}
          >
            <Text style={[styles.modalTitle, { color: colors.text }]}>
              Keep this running?
            </Text>
            <Text style={[styles.modalBody, { color: colors.textSecondary }]}>
              {pendingPersistence?.confirmation}
            </Text>
            {pendingPersistence?.persistence_hint ? (
              <Text style={[styles.modalHint, { color: colors.textMuted }]}>
                {pendingPersistence.persistence_hint}
              </Text>
            ) : null}
            <View style={styles.modalActions}>
              <Pressable
                onPress={() => confirmPersistent(false)}
                style={[
                  styles.modalBtn,
                  {
                    backgroundColor: colors.surface,
                    borderColor: colors.border,
                  },
                ]}
              >
                <Text style={[styles.modalBtnText, { color: colors.text }]}>
                  No, this session only
                </Text>
              </Pressable>
              <Pressable
                onPress={() => confirmPersistent(true)}
                style={[styles.modalBtn, { backgroundColor: colors.primary }]}
              >
                <Text style={[styles.modalBtnText, { color: "#fff" }]}>
                  Yes, keep
                </Text>
              </Pressable>
            </View>
          </View>
        </View>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1 },
  header: {
    padding: Spacing.lg,
    borderBottomWidth: 1,
    gap: 2,
  },
  title: { fontSize: FontSize.xl, fontWeight: "700" },
  subtitle: { fontSize: FontSize.sm },
  inputRow: {
    flexDirection: "row",
    alignItems: "flex-end",
    gap: Spacing.sm,
    margin: Spacing.lg,
    padding: Spacing.sm,
    borderRadius: BorderRadius.lg,
    borderWidth: 1,
  },
  input: {
    flex: 1,
    fontSize: FontSize.md,
    paddingHorizontal: Spacing.sm,
    paddingVertical: Spacing.sm,
    minHeight: 40,
    maxHeight: 120,
  },
  submitBtn: {
    width: 40,
    height: 40,
    borderRadius: 20,
    alignItems: "center",
    justifyContent: "center",
  },
  errorText: {
    paddingHorizontal: Spacing.lg,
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
  modalBackdrop: {
    flex: 1,
    backgroundColor: "rgba(0,0,0,0.45)",
    justifyContent: "center",
    alignItems: "center",
    padding: Spacing.lg,
  },
  modalCard: {
    width: "100%",
    maxWidth: 420,
    borderRadius: BorderRadius.xl,
    borderWidth: 1,
    padding: Spacing.xl,
    gap: Spacing.sm,
  },
  modalTitle: { fontSize: FontSize.xl, fontWeight: "700" },
  modalBody: { fontSize: FontSize.md, lineHeight: 22 },
  modalHint: { fontSize: FontSize.sm, fontStyle: "italic" },
  modalActions: {
    flexDirection: "row",
    gap: Spacing.sm,
    marginTop: Spacing.md,
  },
  modalBtn: {
    flex: 1,
    paddingVertical: Spacing.sm,
    paddingHorizontal: Spacing.md,
    borderRadius: BorderRadius.md,
    alignItems: "center",
    borderWidth: 1,
    borderColor: "transparent",
  },
  modalBtnText: { fontSize: FontSize.sm, fontWeight: "600" },
});
