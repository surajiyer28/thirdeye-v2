/**
 * Live screen — camera grid + scene-analysis feed.
 *
 * - Camera grid: one CameraFeed tile per registered source. Frames arrive
 *   over /ws/feed (subscribed by useLive) and are keyed by source_id.
 * - Add-Camera modal: minimal form (name, source type, optional stream URL
 *   + audio/video capability toggles) that calls api.createSource.
 * - Scene-analysis feed: driven EXPLICITLY by useLive.narrations, which is
 *   populated from /ws/feed analysis payloads (per plan clarification #3).
 *
 * Top-level actions: Start/Stop live session + Add Camera.
 */
import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  ActivityIndicator,
  Modal,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TextInput,
  View,
} from "react-native";
import { Ionicons } from "@expo/vector-icons";

import { CameraFeed } from "../../components/ui/CameraFeed";
import { LiveIndicator } from "../../components/ui/LiveIndicator";
import { LocalCameraPreview } from "../../components/ui/LocalCameraPreview";
import { useTheme } from "../../contexts/ThemeContext";
import { useLive } from "../../hooks/useLive";
import * as api from "../../lib/api";
import { BorderRadius, FontSize, Spacing } from "../../lib/constants";
import type { Source, SourceType } from "../../lib/types";

const SOURCE_TYPES: { value: SourceType; label: string }[] = [
  { value: "webcam", label: "Webcam" },
  { value: "ip_camera", label: "IP camera" },
  { value: "phone", label: "Phone" },
  { value: "smart_glasses", label: "Smart glasses" },
];

export default function LiveScreen() {
  const { colors } = useTheme();
  const [sources, setSources] = useState<Source[]>([]);
  const [sourcesLoading, setSourcesLoading] = useState(true);
  const [sourcesError, setSourcesError] = useState<string | null>(null);

  const {
    frames,
    narrations,
    sessionState,
    error,
    startSession,
    stopSession,
    captureSourceId,
    captureMediaStream,
  } = useLive();

  const [addOpen, setAddOpen] = useState(false);

  // -------------------------------------------------------------------------
  // Initial sources load
  // -------------------------------------------------------------------------
  const loadSources = useCallback(async () => {
    setSourcesError(null);
    try {
      const list = await api.listSources();
      setSources(list);
    } catch (e: unknown) {
      setSourcesError(e instanceof Error ? e.message : "Failed to load sources");
    } finally {
      setSourcesLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSources();
  }, [loadSources]);

  // -------------------------------------------------------------------------
  // Session controls
  // -------------------------------------------------------------------------
  const toggleSession = useCallback(async () => {
    if (sessionState.isLive) {
      await stopSession();
    } else {
      try {
        await startSession(sources.map((s) => s.id));
      } catch {
        // Error already surfaced by useLive.
      }
    }
  }, [sessionState.isLive, sources, startSession, stopSession]);

  const handleSourceAdded = useCallback(
    (s: Source) => {
      setSources((prev) => [...prev, s]);
      setAddOpen(false);
    },
    []
  );

  return (
    <View style={[styles.root, { backgroundColor: colors.background }]}>
      {/* Header */}
      <View style={[styles.header, { borderColor: colors.border }]}>
        <View style={styles.headerLeft}>
          <Text style={[styles.title, { color: colors.text }]}>Live Feed</Text>
          <LiveIndicator
            active={sessionState.isLive}
            label={sessionState.isLive ? "Live" : "Offline"}
          />
        </View>
        <View style={styles.headerActions}>
          <Pressable
            onPress={toggleSession}
            style={({ pressed }) => [
              styles.headerBtn,
              {
                backgroundColor: sessionState.isLive
                  ? colors.criticalBg
                  : colors.primary,
                borderColor: sessionState.isLive
                  ? colors.criticalBorder
                  : colors.primary,
                opacity: pressed ? 0.85 : 1,
              },
            ]}
          >
            <Ionicons
              name={sessionState.isLive ? "stop-circle" : "play-circle"}
              size={16}
              color={sessionState.isLive ? colors.critical : "#fff"}
            />
            <Text
              style={[
                styles.headerBtnText,
                {
                  color: sessionState.isLive ? colors.critical : "#fff",
                },
              ]}
            >
              {sessionState.isLive ? "Stop" : "Start"}
            </Text>
          </Pressable>
          <Pressable
            onPress={() => setAddOpen(true)}
            style={({ pressed }) => [
              styles.headerBtn,
              {
                backgroundColor: colors.surface,
                borderColor: colors.border,
                opacity: pressed ? 0.7 : 1,
              },
            ]}
          >
            <Ionicons name="add" size={16} color={colors.text} />
            <Text style={[styles.headerBtnText, { color: colors.text }]}>
              Add Camera
            </Text>
          </Pressable>
        </View>
      </View>

      {error ? (
        <Text style={[styles.errorText, { color: colors.critical }]}>{error}</Text>
      ) : null}
      {sourcesError ? (
        <Text style={[styles.errorText, { color: colors.critical }]}>
          {sourcesError}
        </Text>
      ) : null}

      <ScrollView
        contentContainerStyle={styles.scrollContent}
        showsVerticalScrollIndicator={false}
      >
        {/* Camera grid */}
        {sourcesLoading ? (
          <View style={styles.loadingBox}>
            <ActivityIndicator color={colors.primary} />
          </View>
        ) : sources.length === 0 ? (
          <View
            style={[
              styles.emptyBox,
              { borderColor: colors.border, backgroundColor: colors.surface },
            ]}
          >
            <Ionicons name="videocam-outline" size={36} color={colors.textMuted} />
            <Text style={[styles.emptyTitle, { color: colors.text }]}>
              No cameras yet
            </Text>
            <Text
              style={[styles.emptySub, { color: colors.textSecondary }]}
            >
              Add your first source to start streaming.
            </Text>
            <Pressable
              onPress={() => setAddOpen(true)}
              style={[styles.emptyBtn, { backgroundColor: colors.primary }]}
            >
              <Text style={{ color: "#fff", fontWeight: "600" }}>Add Camera</Text>
            </Pressable>
          </View>
        ) : (
          <View style={styles.grid}>
            {/* W9: self-view occupies the first grid cell while streaming.
                Renders the raw MediaStream from useCaptureStream — distinct
                from CameraFeed below, which shows server-analysed frames. */}
            {sessionState.isLive && captureMediaStream ? (
              <View key="__self_view" style={styles.gridItem}>
                <LocalCameraPreview
                  size="large"
                  stream={captureMediaStream}
                  label={
                    sources.find((s) => s.id === captureSourceId)?.name ??
                    "This Browser"
                  }
                />
              </View>
            ) : null}
            {sources
              // Hide the server-side tile for the browser-capture source —
              // the self-view above is the canonical view of that stream and
              // the server never renders its own frames back for it.
              .filter((s) => s.id !== captureSourceId)
              .map((s) => (
                <View key={s.id} style={styles.gridItem}>
                  <CameraFeed
                    source={s}
                    frame={frames.get(s.id) ?? null}
                    isLive={sessionState.isLive}
                  />
                </View>
              ))}
          </View>
        )}

        {/* Scene analysis feed — driven by useLive.narrations (/ws/feed) */}
        <SceneAnalysisFeed
          narrations={narrations}
          sources={sources}
          isLive={sessionState.isLive}
        />
      </ScrollView>

      <AddCameraModal
        visible={addOpen}
        onClose={() => setAddOpen(false)}
        onCreated={handleSourceAdded}
      />
    </View>
  );
}

// ---------------------------------------------------------------------------
// Scene-analysis feed
// ---------------------------------------------------------------------------

interface FeedProps {
  narrations: ReturnType<typeof useLive>["narrations"];
  sources: Source[];
  isLive: boolean;
}

function SceneAnalysisFeed({ narrations, sources, isLive }: FeedProps) {
  const { colors } = useTheme();

  const sourceNameById = useMemo(() => {
    const m = new Map<string, string>();
    for (const s of sources) m.set(s.id, s.name);
    return m;
  }, [sources]);

  return (
    <View style={styles.feedWrap}>
      <View style={styles.feedHeader}>
        <Text style={[styles.sectionTitle, { color: colors.text }]}>
          Scene Analysis
        </Text>
        <Text style={[styles.feedHint, { color: colors.textMuted }]}>
          via /ws/feed
        </Text>
      </View>
      {narrations.length === 0 ? (
        <Text style={[styles.feedEmpty, { color: colors.textMuted }]}>
          {isLive
            ? "Waiting for scene analysis…"
            : "Start the session to see real-time scene analysis."}
        </Text>
      ) : (
        narrations.map((n) => {
          const timeStr = new Date(n.timestamp).toLocaleTimeString([], {
            hour: "2-digit",
            minute: "2-digit",
          });
          const sourceName =
            sourceNameById.get(n.sourceId) || n.sourceId.slice(0, 6);
          return (
            <View
              key={n.id}
              style={[
                styles.feedRow,
                { borderColor: colors.border, backgroundColor: colors.surface },
              ]}
            >
              <Text style={[styles.feedTime, { color: colors.textMuted }]}>
                {timeStr}
              </Text>
              <Text style={[styles.feedSource, { color: colors.primary }]}>
                {sourceName}
              </Text>
              <Text
                style={[styles.feedText, { color: colors.text }]}
                numberOfLines={2}
              >
                {n.text}
              </Text>
            </View>
          );
        })
      )}
    </View>
  );
}

// ---------------------------------------------------------------------------
// Add-Camera Modal
// ---------------------------------------------------------------------------

interface AddModalProps {
  visible: boolean;
  onClose: () => void;
  onCreated: (s: Source) => void;
}

function AddCameraModal({ visible, onClose, onCreated }: AddModalProps) {
  const { colors } = useTheme();
  const [name, setName] = useState("");
  const [sourceType, setSourceType] = useState<SourceType>("webcam");
  const [streamUrl, setStreamUrl] = useState("");
  const [hasAudio, setHasAudio] = useState(true);
  const [hasVideo, setHasVideo] = useState(true);
  const [isMobile, setIsMobile] = useState(false);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (!visible) {
      setName("");
      setSourceType("webcam");
      setStreamUrl("");
      setHasAudio(true);
      setHasVideo(true);
      setIsMobile(false);
      setErr(null);
      setSaving(false);
    }
  }, [visible]);

  const handleSave = useCallback(async () => {
    if (!name.trim()) {
      setErr("Please enter a name.");
      return;
    }
    setErr(null);
    setSaving(true);
    try {
      const source = await api.createSource({
        name: name.trim(),
        source_type: sourceType,
        stream_url: streamUrl.trim() || null,
        capabilities: {
          has_audio: hasAudio,
          has_video: hasVideo,
          is_mobile: isMobile,
          is_wearable: sourceType === "smart_glasses",
          pov: sourceType === "smart_glasses" ? "first_person" : "unknown",
          fixed_location: null,
        },
      });
      onCreated(source);
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : "Failed to create source");
    } finally {
      setSaving(false);
    }
  }, [name, sourceType, streamUrl, hasAudio, hasVideo, isMobile, onCreated]);

  return (
    <Modal
      visible={visible}
      animationType="slide"
      transparent
      onRequestClose={onClose}
    >
      <View style={styles.modalBackdrop}>
        <View
          style={[
            styles.modalCard,
            { backgroundColor: colors.background, borderColor: colors.border },
          ]}
        >
          <View style={styles.modalHeader}>
            <Text style={[styles.modalTitle, { color: colors.text }]}>
              Add Camera
            </Text>
            <Pressable onPress={onClose} hitSlop={12}>
              <Ionicons name="close" size={22} color={colors.textSecondary} />
            </Pressable>
          </View>

          <Text style={[styles.modalLabel, { color: colors.textSecondary }]}>
            Name
          </Text>
          <TextInput
            value={name}
            onChangeText={setName}
            placeholder="e.g. Kitchen, Front Door"
            placeholderTextColor={colors.textMuted}
            style={[
              styles.modalInput,
              {
                color: colors.text,
                borderColor: colors.border,
                backgroundColor: colors.surface,
              },
            ]}
          />

          <Text style={[styles.modalLabel, { color: colors.textSecondary }]}>
            Source type
          </Text>
          <View style={styles.typeRow}>
            {SOURCE_TYPES.map((t) => {
              const active = sourceType === t.value;
              return (
                <Pressable
                  key={t.value}
                  onPress={() => setSourceType(t.value)}
                  style={[
                    styles.typePill,
                    {
                      backgroundColor: active ? colors.primary : colors.surface,
                      borderColor: active ? colors.primary : colors.border,
                    },
                  ]}
                >
                  <Text
                    style={[
                      styles.typePillText,
                      { color: active ? "#fff" : colors.text },
                    ]}
                  >
                    {t.label}
                  </Text>
                </Pressable>
              );
            })}
          </View>

          <Text style={[styles.modalLabel, { color: colors.textSecondary }]}>
            Stream URL (optional)
          </Text>
          <TextInput
            value={streamUrl}
            onChangeText={setStreamUrl}
            placeholder="rtsp://… or http://…"
            placeholderTextColor={colors.textMuted}
            autoCapitalize="none"
            style={[
              styles.modalInput,
              {
                color: colors.text,
                borderColor: colors.border,
                backgroundColor: colors.surface,
              },
            ]}
          />

          <View style={styles.toggleRow}>
            <Text style={[styles.toggleLabel, { color: colors.text }]}>
              Has video
            </Text>
            <Switch value={hasVideo} onValueChange={setHasVideo} />
          </View>
          <View style={styles.toggleRow}>
            <Text style={[styles.toggleLabel, { color: colors.text }]}>
              Has audio
            </Text>
            <Switch value={hasAudio} onValueChange={setHasAudio} />
          </View>
          <View style={styles.toggleRow}>
            <Text style={[styles.toggleLabel, { color: colors.text }]}>
              Mobile device
            </Text>
            <Switch value={isMobile} onValueChange={setIsMobile} />
          </View>

          {err ? (
            <Text style={[styles.errorText, { color: colors.critical }]}>{err}</Text>
          ) : null}

          <View style={styles.modalActions}>
            <Pressable
              onPress={onClose}
              style={[
                styles.modalBtn,
                { borderColor: colors.border, backgroundColor: colors.surface },
              ]}
            >
              <Text style={[styles.modalBtnText, { color: colors.text }]}>
                Cancel
              </Text>
            </Pressable>
            <Pressable
              onPress={handleSave}
              disabled={saving}
              style={[
                styles.modalBtn,
                { backgroundColor: colors.primary, opacity: saving ? 0.7 : 1 },
              ]}
            >
              <Text style={[styles.modalBtnText, { color: "#fff" }]}>
                {saving ? "Saving…" : "Save"}
              </Text>
            </Pressable>
          </View>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1 },
  header: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    padding: Spacing.lg,
    borderBottomWidth: 1,
    gap: Spacing.md,
    flexWrap: "wrap",
  },
  headerLeft: {
    flexDirection: "row",
    alignItems: "center",
    gap: Spacing.md,
  },
  headerActions: {
    flexDirection: "row",
    gap: Spacing.sm,
  },
  title: { fontSize: FontSize.xl, fontWeight: "700" },
  headerBtn: {
    flexDirection: "row",
    alignItems: "center",
    gap: Spacing.xs,
    paddingHorizontal: Spacing.md,
    paddingVertical: Spacing.sm,
    borderRadius: BorderRadius.md,
    borderWidth: 1,
  },
  headerBtnText: { fontSize: FontSize.sm, fontWeight: "600" },
  errorText: {
    paddingHorizontal: Spacing.lg,
    paddingTop: Spacing.sm,
    fontSize: FontSize.sm,
  },
  scrollContent: {
    padding: Spacing.lg,
    gap: Spacing.xl,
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
  emptyBtn: {
    marginTop: Spacing.sm,
    paddingHorizontal: Spacing.lg,
    paddingVertical: Spacing.sm,
    borderRadius: BorderRadius.md,
  },
  grid: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: Spacing.md,
  },
  gridItem: {
    width: Platform.OS === "web" ? "48%" : "100%",
    minWidth: 260,
    flexGrow: 1,
  },
  feedWrap: { gap: Spacing.sm },
  feedHeader: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "baseline",
  },
  sectionTitle: { fontSize: FontSize.lg, fontWeight: "700" },
  feedHint: { fontSize: FontSize.xs, fontWeight: "500" },
  feedEmpty: { fontSize: FontSize.sm, fontStyle: "italic" },
  feedRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: Spacing.sm,
    padding: Spacing.sm,
    borderWidth: 1,
    borderRadius: BorderRadius.md,
  },
  feedTime: { fontSize: FontSize.xs, fontWeight: "600", width: 48 },
  feedSource: { fontSize: FontSize.xs, fontWeight: "700", width: 90 },
  feedText: { flex: 1, fontSize: FontSize.sm },
  modalBackdrop: {
    flex: 1,
    backgroundColor: "rgba(0,0,0,0.45)",
    justifyContent: "center",
    alignItems: "center",
    padding: Spacing.lg,
  },
  modalCard: {
    width: "100%",
    maxWidth: 480,
    borderRadius: BorderRadius.xl,
    borderWidth: 1,
    padding: Spacing.xl,
    gap: Spacing.sm,
  },
  modalHeader: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    marginBottom: Spacing.sm,
  },
  modalTitle: { fontSize: FontSize.xl, fontWeight: "700" },
  modalLabel: {
    fontSize: FontSize.xs,
    fontWeight: "600",
    textTransform: "uppercase",
    letterSpacing: 0.5,
    marginTop: Spacing.sm,
  },
  modalInput: {
    borderWidth: 1,
    borderRadius: BorderRadius.md,
    paddingHorizontal: Spacing.md,
    paddingVertical: Spacing.sm,
    fontSize: FontSize.md,
  },
  typeRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: Spacing.xs,
  },
  typePill: {
    borderWidth: 1,
    paddingHorizontal: Spacing.md,
    paddingVertical: Spacing.xs,
    borderRadius: BorderRadius.pill,
  },
  typePillText: { fontSize: FontSize.sm, fontWeight: "600" },
  toggleRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingVertical: Spacing.xs,
  },
  toggleLabel: { fontSize: FontSize.md },
  modalActions: {
    flexDirection: "row",
    gap: Spacing.sm,
    marginTop: Spacing.lg,
  },
  modalBtn: {
    flex: 1,
    paddingVertical: Spacing.sm,
    borderRadius: BorderRadius.md,
    borderWidth: 1,
    alignItems: "center",
    borderColor: "transparent",
  },
  modalBtnText: { fontSize: FontSize.md, fontWeight: "600" },
});
