/**
 * Memory detail — adapted from recall-ai/mobile/app/memory/[id].tsx,
 * restyled for ThirdEyeColors and trimmed to match v2's Memory shape
 * (no `confidence` field on memories; `duration_sec`, `summary`,
 * `transcript`, `entities` are shared).
 */
import React from "react";
import {
  Alert as RNAlert,
  ActivityIndicator,
  Image,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { useLocalSearchParams, useRouter, Stack } from "expo-router";
import { Ionicons } from "@expo/vector-icons";

import { useTheme } from "../../contexts/ThemeContext";
import { useApi } from "../../hooks/useApi";
import * as api from "../../lib/api";
import { BorderRadius, FontSize, Spacing } from "../../lib/constants";
import type { Memory } from "../../lib/types";

export default function MemoryDetailScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const router = useRouter();
  const { colors } = useTheme();

  const memoryApi = useApi<Memory>(
    () => api.getMemory(id as string),
    [id]
  );
  const memory = memoryApi.data;

  const handleDelete = () => {
    if (!id) return;
    RNAlert.alert("Delete Memory", "This cannot be undone.", [
      { text: "Cancel", style: "cancel" },
      {
        text: "Delete",
        style: "destructive",
        onPress: async () => {
          try {
            await api.deleteMemory(id as string);
            router.back();
          } catch (e) {
            RNAlert.alert(
              "Failed to delete",
              e instanceof Error ? e.message : "Please try again."
            );
          }
        },
      },
    ]);
  };

  if (memoryApi.loading) {
    return (
      <View style={[styles.loadingRoot, { backgroundColor: colors.background }]}>
        <Stack.Screen options={{ title: "Memory", headerShown: true }} />
        <ActivityIndicator color={colors.primary} />
      </View>
    );
  }

  if (memoryApi.error || !memory) {
    return (
      <View style={[styles.loadingRoot, { backgroundColor: colors.background }]}>
        <Stack.Screen options={{ title: "Memory", headerShown: true }} />
        <Text style={[styles.notFound, { color: colors.textMuted }]}>
          Memory not found
        </Text>
      </View>
    );
  }

  const dt = new Date(memory.created_at);

  return (
    <ScrollView
      style={[styles.container, { backgroundColor: colors.background }]}
      contentContainerStyle={styles.content}
    >
      <Stack.Screen options={{ title: "Memory", headerShown: true }} />

      <Text style={[styles.date, { color: colors.text }]}>
        {dt.toLocaleDateString(undefined, {
          weekday: "long",
          month: "short",
          day: "numeric",
        })}
        {" · "}
        {dt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
      </Text>

      <View style={styles.metaRow}>
        {memory.tier != null ? (
          <MetaPill label={`Tier ${memory.tier}`} color={colors.primary} bg={colors.primaryLight} />
        ) : null}
        {memory.source_type ? (
          <MetaPill
            label={memory.source_type}
            color={colors.textSecondary}
            bg={colors.surface}
          />
        ) : null}
        {memory.noise_level ? (
          <MetaPill
            label={`noise: ${memory.noise_level}`}
            color={colors.textSecondary}
            bg={colors.surface}
          />
        ) : null}
      </View>

      {memory.duration_sec != null && memory.duration_sec > 0 ? (
        <Text style={[styles.meta, { color: colors.textSecondary }]}>
          Duration: {Math.max(1, Math.round(memory.duration_sec / 60))} min
        </Text>
      ) : null}

      {memory.entities.length > 0 ? (
        <>
          <Text style={[styles.sectionTitle, { color: colors.text }]}>
            Key Entities
          </Text>
          <View style={styles.tags}>
            {memory.entities.map((e) => (
              <View
                key={e.id}
                style={[
                  styles.tag,
                  { backgroundColor: colors.surface, borderColor: colors.border },
                ]}
              >
                <Text style={[styles.tagText, { color: colors.primary }]}>
                  {e.value}
                </Text>
                <Text style={[styles.tagType, { color: colors.textMuted }]}>
                  {e.type}
                </Text>
              </View>
            ))}
          </View>
        </>
      ) : null}

      <FrameSamples refs={memory.image_refs} />

      {memory.summary ? (
        <>
          <Text style={[styles.sectionTitle, { color: colors.text }]}>
            Summary
          </Text>
          <Text style={[styles.body, { color: colors.text }]}>
            {memory.summary}
          </Text>
        </>
      ) : null}

      {memory.transcript ? (
        <>
          <Text style={[styles.sectionTitle, { color: colors.text }]}>
            Full Transcript
          </Text>
          <View
            style={[
              styles.transcriptBox,
              { backgroundColor: colors.surface, borderColor: colors.border },
            ]}
          >
            <Text style={[styles.transcript, { color: colors.textSecondary }]}>
              {memory.transcript}
            </Text>
          </View>
        </>
      ) : null}

      <Pressable style={styles.deleteBtn} onPress={handleDelete}>
        <Ionicons name="trash-outline" size={18} color={colors.critical} />
        <Text style={[styles.deleteText, { color: colors.critical }]}>
          Delete Memory
        </Text>
      </Pressable>
    </ScrollView>
  );
}

// The audio-arm memory worker attaches a compact snapshot of the video
// buffer around the audio event to ``memory.image_refs``. Shape is
// ``{count, first_ts, last_ts, samples: [{ts, frame_b64}, ...]}`` — the
// backend caps samples at first+last frames to keep the JSONB payload
// small. Anything that doesn't look like that (legacy ``{paths: [...]}``
// rows or null) silently renders nothing.
type FrameSample = { ts?: string; frame_b64?: unknown };

function FrameSamples({ refs }: { refs: Record<string, unknown> | undefined }) {
  const { colors } = useTheme();
  if (!refs || typeof refs !== "object") return null;
  const samples = Array.isArray((refs as { samples?: unknown }).samples)
    ? ((refs as { samples: FrameSample[] }).samples)
    : [];
  const withB64 = samples.filter(
    (s): s is { ts?: string; frame_b64: string } =>
      s != null && typeof s.frame_b64 === "string" && s.frame_b64.length > 0
  );
  if (withB64.length === 0) return null;
  const count =
    typeof (refs as { count?: unknown }).count === "number"
      ? ((refs as { count: number }).count)
      : withB64.length;

  return (
    <>
      <Text style={[styles.sectionTitle, { color: colors.text }]}>
        Frames{count !== withB64.length ? ` (${withB64.length} of ${count})` : ` (${count})`}
      </Text>
      <ScrollView
        horizontal
        showsHorizontalScrollIndicator={false}
        contentContainerStyle={styles.frameRow}
      >
        {withB64.map((s, i) => (
          <Image
            key={i}
            source={{ uri: `data:image/jpeg;base64,${s.frame_b64}` }}
            style={[styles.frameThumb, { borderColor: colors.border }]}
            resizeMode="cover"
          />
        ))}
      </ScrollView>
    </>
  );
}

function MetaPill({
  label,
  color,
  bg,
}: {
  label: string;
  color: string;
  bg: string;
}) {
  return (
    <View style={[styles.pill, { backgroundColor: bg }]}>
      <Text style={[styles.pillText, { color }]}>{label}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  loadingRoot: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
  },
  notFound: { fontSize: FontSize.md },
  content: { padding: Spacing.xl, paddingBottom: Spacing.xxl * 2 },
  date: { fontSize: FontSize.xl, fontWeight: "700" },
  meta: { fontSize: FontSize.sm, marginTop: Spacing.xs },
  metaRow: {
    flexDirection: "row",
    gap: Spacing.xs,
    flexWrap: "wrap",
    marginTop: Spacing.sm,
  },
  pill: {
    paddingHorizontal: Spacing.sm,
    paddingVertical: 3,
    borderRadius: BorderRadius.pill,
  },
  pillText: { fontSize: FontSize.xs, fontWeight: "600", letterSpacing: 0.5 },
  sectionTitle: {
    fontSize: FontSize.md,
    fontWeight: "700",
    marginTop: Spacing.xl,
    marginBottom: Spacing.sm,
  },
  tags: { flexDirection: "row", flexWrap: "wrap", gap: Spacing.sm },
  tag: {
    borderWidth: 1,
    borderRadius: BorderRadius.md,
    paddingHorizontal: Spacing.md,
    paddingVertical: Spacing.sm,
    flexDirection: "row",
    gap: Spacing.xs,
    alignItems: "center",
  },
  tagText: { fontSize: FontSize.sm, fontWeight: "600" },
  tagType: { fontSize: FontSize.xs },
  frameRow: { gap: Spacing.sm, paddingVertical: Spacing.xs },
  frameThumb: {
    width: 160,
    height: 90,
    borderRadius: BorderRadius.md,
    borderWidth: 1,
    backgroundColor: "#000",
  },
  body: { fontSize: FontSize.md, lineHeight: 24 },
  transcriptBox: {
    borderWidth: 1,
    borderRadius: BorderRadius.lg,
    padding: Spacing.lg,
  },
  transcript: { fontSize: FontSize.sm, lineHeight: 22 },
  deleteBtn: {
    flexDirection: "row",
    alignItems: "center",
    gap: Spacing.sm,
    marginTop: Spacing.xxl,
    alignSelf: "center",
    padding: Spacing.md,
  },
  deleteText: { fontSize: FontSize.md, fontWeight: "600" },
});
