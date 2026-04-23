/**
 * Chat tab — primary conversation screen.
 *
 * Two conversation modes (plan §9.4.1):
 *   - Mode B (default): text chat against POST /api/v1/chat.
 *   - Mode A (Live): voice + vision streaming — gated behind a "Go Live" card.
 *     The actual voice response path is currently in fallback/text mode
 *     because Gemini Live streaming is a known deferred item, but all the
 *     switch-on/off plumbing is live through useLive.
 *
 * Phase-6 updates versus Phase 5:
 *   - Go Live button on the card calls useLive.startSession (which starts
 *     every registered camera + opens /ws/feed). Pressing again stops.
 *   - Pulsing LiveIndicator appears when session is live.
 *   - Microphone button toggles conversation mode via useLive.toggleConversation.
 */
import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import { Ionicons } from "@expo/vector-icons";

import { ChatBubble } from "../../components/ChatBubble";
import { LiveIndicator } from "../../components/ui/LiveIndicator";
import { LocalCameraPreview } from "../../components/ui/LocalCameraPreview";
import { useTheme } from "../../contexts/ThemeContext";
import { useApi } from "../../hooks/useApi";
import { useChat } from "../../hooks/useChat";
import { useLive } from "../../hooks/useLive";
import * as api from "../../lib/api";
import { BorderRadius, FontSize, Spacing } from "../../lib/constants";

export default function ChatScreen() {
  const { colors } = useTheme();
  const { messages, loading, sendMessage } = useChat();

  const [input, setInput] = useState("");
  const scrollRef = useRef<ScrollView>(null);

  const {
    sessionState,
    startSession,
    stopSession,
    toggleConversation,
    error: liveError,
    captureMediaStream,
    captureFramesSent,
    captureAudioChunksSent,
  } = useLive();
  const [starting, setStarting] = useState(false);

  const sourcesApi = useApi(() => api.listSources(), []);
  const tasksApi = useApi(() => api.listMonitoringTasks(), []);
  const sourceCount = sourcesApi.data?.length ?? 0;
  const activeTaskCount =
    tasksApi.data?.tasks.filter((t) => t.status === "active").length ?? 0;

  useEffect(() => {
    requestAnimationFrame(() => {
      scrollRef.current?.scrollToEnd({ animated: true });
    });
  }, [messages.length, loading]);

  const onSend = useCallback(() => {
    const t = input.trim();
    if (!t) return;
    setInput("");
    sendMessage(t);
  }, [input, sendMessage]);

  const onToggleLive = useCallback(async () => {
    if (sessionState.isLive) {
      await stopSession();
      return;
    }
    setStarting(true);
    try {
      await startSession(sourcesApi.data?.map((s) => s.id));
    } catch {
      // Error already tracked inside useLive.
    } finally {
      setStarting(false);
    }
  }, [sessionState.isLive, sourcesApi.data, startSession, stopSession]);

  return (
    <KeyboardAvoidingView
      behavior={Platform.OS === "ios" ? "padding" : undefined}
      style={[styles.root, { backgroundColor: colors.background }]}
      keyboardVerticalOffset={Platform.OS === "ios" ? 64 : 0}
    >
      <GoLiveCard
        sourceCount={sourceCount}
        activeTaskCount={activeTaskCount}
        isLive={sessionState.isLive}
        isStarting={starting}
        conversationIsLive={sessionState.conversationIsLive}
        onToggleLive={onToggleLive}
        onToggleConversation={toggleConversation}
      />

      {liveError ? (
        <Text style={[styles.errorText, { color: colors.critical }]}>
          {liveError}
        </Text>
      ) : null}

      <ScrollView
        ref={scrollRef}
        style={styles.conversation}
        contentContainerStyle={{
          paddingVertical: Spacing.md,
          flexGrow: 1,
        }}
      >
        {messages.length === 0 ? (
          <View style={styles.emptyState}>
            <Ionicons
              name="sparkles-outline"
              size={32}
              color={colors.textMuted}
            />
            <Text style={[styles.emptyText, { color: colors.textSecondary }]}>
              Ask about what your cameras have seen, or give Third Eye a
              monitoring task like &quot;alert me if you see a person&quot;.
            </Text>
          </View>
        ) : (
          messages.map((m, i) => (
            <ChatBubble
              key={`${m.role}-${i}`}
              message={m}
              onFollowUp={(t) => sendMessage(t)}
            />
          ))
        )}

        {loading ? (
          <View style={styles.loadingRow}>
            <ActivityIndicator color={colors.primary} />
            <Text style={[styles.loadingText, { color: colors.textSecondary }]}>
              Thinking…
            </Text>
          </View>
        ) : null}
      </ScrollView>

      <View
        style={[
          styles.composer,
          {
            backgroundColor: colors.surface,
            borderTopColor: colors.border,
          },
        ]}
      >
        <TextInput
          value={input}
          onChangeText={setInput}
          placeholder="Ask Third Eye…"
          placeholderTextColor={colors.textMuted}
          style={[
            styles.input,
            {
              color: colors.text,
              backgroundColor: colors.background,
              borderColor: colors.border,
            },
          ]}
          onSubmitEditing={onSend}
          multiline
        />
        <Pressable
          onPress={onSend}
          disabled={!input.trim() || loading}
          style={[
            styles.sendButton,
            {
              backgroundColor: colors.primary,
              opacity: !input.trim() || loading ? 0.5 : 1,
            },
          ]}
        >
          <Ionicons name="send" size={18} color="#fff" />
        </Pressable>
      </View>

      {/* W9: self-view overlay. Rendered last so it paints over the
          ScrollView but sits under the Go Live card (which is above it in
          normal flow). dismissible: user can tap ✕; re-appears on the next
          Go Live toggle via stream null → non-null transition inside the
          preview component. */}
      {sessionState.isLive ? (
        <LocalCameraPreview
          size="small"
          stream={captureMediaStream}
          label="You"
          dismissible
          stats={
            __DEV__
              ? {
                  framesSent: captureFramesSent,
                  audioChunksSent: captureAudioChunksSent,
                }
              : null
          }
          style={styles.selfViewCorner}
        />
      ) : null}
    </KeyboardAvoidingView>
  );
}

interface GoLiveCardProps {
  sourceCount: number;
  activeTaskCount: number;
  isLive: boolean;
  isStarting: boolean;
  conversationIsLive: boolean;
  onToggleLive: () => void;
  onToggleConversation: () => void;
}

function GoLiveCard({
  sourceCount,
  activeTaskCount,
  isLive,
  isStarting,
  conversationIsLive,
  onToggleLive,
  onToggleConversation,
}: GoLiveCardProps) {
  const { colors } = useTheme();

  const summary =
    sourceCount === 0
      ? "No sources connected yet — add a camera on the Live tab."
      : `${sourceCount} ${sourceCount === 1 ? "source" : "sources"} · ${activeTaskCount} active ${activeTaskCount === 1 ? "task" : "tasks"}`;

  const cardBg = isLive ? colors.criticalBg : colors.primaryLight;
  const cardBorder = isLive ? colors.criticalBorder : colors.border;
  const btnBg = isLive ? colors.critical : colors.primary;

  return (
    <View
      style={[
        styles.goLive,
        { backgroundColor: cardBg, borderColor: cardBorder },
      ]}
    >
      <View style={{ flex: 1, gap: 2 }}>
        <View style={styles.goLiveTitleRow}>
          <Text style={[styles.goLiveTitle, { color: colors.text }]}>
            Go Live
          </Text>
          <LiveIndicator
            active={isLive}
            label={isLive ? "Live" : undefined}
          />
        </View>
        <Text style={[styles.goLiveSubtitle, { color: colors.textSecondary }]}>
          {summary}
        </Text>
      </View>

      <Pressable
        onPress={onToggleConversation}
        disabled={!isLive}
        style={({ pressed }) => [
          styles.micBtn,
          {
            backgroundColor: colors.background,
            borderColor: colors.border,
            opacity: !isLive ? 0.4 : pressed ? 0.7 : 1,
          },
        ]}
        hitSlop={6}
      >
        <Ionicons
          name={conversationIsLive ? "mic" : "mic-off"}
          size={16}
          color={conversationIsLive ? colors.primary : colors.textSecondary}
        />
      </Pressable>

      <Pressable
        onPress={onToggleLive}
        disabled={isStarting}
        style={({ pressed }) => [
          styles.goLiveButton,
          {
            backgroundColor: btnBg,
            opacity: isStarting ? 0.7 : pressed ? 0.85 : 1,
          },
        ]}
      >
        {isStarting ? (
          <ActivityIndicator size="small" color="#fff" />
        ) : (
          <Ionicons
            name={isLive ? "stop-circle" : "videocam"}
            size={16}
            color="#fff"
          />
        )}
        <Text style={styles.goLiveButtonText}>
          {isLive ? "Stop" : isStarting ? "Starting…" : "Start"}
        </Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1 },
  goLive: {
    flexDirection: "row",
    alignItems: "center",
    gap: Spacing.md,
    margin: Spacing.md,
    padding: Spacing.md,
    borderRadius: BorderRadius.lg,
    borderWidth: 1,
  },
  goLiveTitleRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: Spacing.sm,
  },
  goLiveTitle: { fontSize: FontSize.md, fontWeight: "700" },
  goLiveSubtitle: { fontSize: FontSize.sm, lineHeight: 18 },
  micBtn: {
    width: 36,
    height: 36,
    borderRadius: 18,
    borderWidth: 1,
    alignItems: "center",
    justifyContent: "center",
  },
  goLiveButton: {
    flexDirection: "row",
    alignItems: "center",
    gap: Spacing.xs,
    borderRadius: BorderRadius.md,
    paddingHorizontal: Spacing.md,
    paddingVertical: Spacing.sm,
  },
  goLiveButtonText: { color: "#fff", fontWeight: "700", fontSize: FontSize.sm },
  errorText: {
    paddingHorizontal: Spacing.lg,
    paddingBottom: Spacing.sm,
    fontSize: FontSize.sm,
  },
  conversation: { flex: 1 },
  emptyState: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
    padding: Spacing.xl,
    gap: Spacing.md,
    minHeight: 200,
  },
  emptyText: {
    fontSize: FontSize.md,
    textAlign: "center",
    lineHeight: 22,
    maxWidth: 360,
  },
  loadingRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: Spacing.sm,
    paddingHorizontal: Spacing.xl,
    paddingVertical: Spacing.sm,
  },
  loadingText: { fontSize: FontSize.sm },
  composer: {
    flexDirection: "row",
    alignItems: "flex-end",
    gap: Spacing.sm,
    padding: Spacing.md,
    borderTopWidth: 1,
  },
  input: {
    flex: 1,
    fontSize: FontSize.md,
    paddingHorizontal: Spacing.md,
    paddingVertical: 10,
    borderRadius: BorderRadius.md,
    borderWidth: 1,
    maxHeight: 120,
  },
  sendButton: {
    width: 40,
    height: 40,
    borderRadius: 20,
    alignItems: "center",
    justifyContent: "center",
  },
  selfViewCorner: {
    position: "absolute",
    right: Spacing.lg,
    // Sits above the composer (~68px tall incl. border) with a margin so it
    // never overlaps the send button. ScrollView lives above us so
    // interactions pass through as long as the overlay is outside the list.
    bottom: 84,
    zIndex: 2,
  },
});
