/**
 * LocalCameraPreview — self-view tile for the browser capture stream.
 *
 * This is the UI counterpart to ``useCaptureStream`` (W3). It takes the
 * ``MediaStream`` already feeding ``/ws/capture`` and renders it locally so
 * pressing Go Live produces a visible artefact (the user's own camera),
 * rather than a silent background upload.
 *
 * Two deliberate split points:
 *
 *   - **Platform**. Browsers own ``MediaStream`` + ``<video srcObject>``;
 *     native Metro doesn't. On ``Platform.OS !== "web"`` we render a neutral
 *     placeholder so the component can be rendered from shared screens
 *     without guards at every call site. Native capture arrives in a later
 *     commit.
 *   - **Size**. ``size="small"`` is the Chat corner overlay (160×120 with a
 *     dismiss affordance); ``size="large"`` is a full-width grid tile on
 *     Live (16:9). The props stay flat — no variants object — so the two
 *     screens can read the call sites at a glance.
 *
 * Deliberate non-behaviours:
 *
 *   - Always ``muted``: playing back the user's own mic loops back as
 *     feedback. Browsers also refuse ``autoPlay`` on unmuted video in many
 *     profiles, so muted is both correct and required.
 *   - Never changes stream routing; useCaptureStream remains the sole owner
 *     of getUserMedia + ``/ws/capture``. This component is read-only.
 *   - Element identity is stable across stream toggles — we don't unmount
 *     when ``stream === null`` to avoid flicker when the session restarts.
 */
import React, { useEffect, useRef, useState } from "react";
import {
  Platform,
  Pressable,
  StyleSheet,
  Text,
  View,
  type ViewStyle,
} from "react-native";
import { Ionicons } from "@expo/vector-icons";

import { LiveIndicator } from "./LiveIndicator";
import { useTheme } from "../../contexts/ThemeContext";
import { BorderRadius, FontSize, Spacing } from "../../lib/constants";

export interface LocalCameraPreviewProps {
  /** Source of truth — the MediaStream returned by useCaptureStream/useLive. */
  stream: MediaStream | null;
  /** Small = corner overlay on Chat; large = primary tile on Live grid. */
  size?: "small" | "large";
  /** Optional label rendered over the tile (e.g. source.name or "You"). */
  label?: string;
  /** Optional dev overlay. Pass null in prod; Chat opts in only in __DEV__. */
  stats?: { framesSent: number; audioChunksSent: number } | null;
  /** Chat-only: small ✕ that hides the tile until the next live toggle. */
  dismissible?: boolean;
  /** Container override — mostly used by Chat to position the corner overlay. */
  style?: ViewStyle;
}

const SMALL_SIZE = { width: 160, height: 120 };

export function LocalCameraPreview({
  stream,
  size = "small",
  label,
  stats,
  dismissible,
  style,
}: LocalCameraPreviewProps) {
  const { colors } = useTheme();
  const videoRef = useRef<HTMLVideoElement | null>(null);

  // Dismissal lives on this component so the parent screen doesn't need to
  // babysit it; we auto-reveal again on every stream transition from null →
  // not-null so a second Go Live press brings the tile back.
  const [hidden, setHidden] = useState(false);
  const prevStreamRef = useRef<MediaStream | null>(null);
  useEffect(() => {
    const prev = prevStreamRef.current;
    if (!prev && stream) setHidden(false);
    prevStreamRef.current = stream;
  }, [stream]);

  // Imperatively assign srcObject; React doesn't understand it as a JSX prop.
  useEffect(() => {
    if (Platform.OS !== "web") return;
    const el = videoRef.current;
    if (!el) return;
    el.srcObject = stream ?? null;
    return () => {
      if (el) el.srcObject = null;
    };
  }, [stream]);

  if (dismissible && hidden) return null;

  const isActive = stream != null;
  const isLarge = size === "large";

  const containerSizing: ViewStyle = isLarge
    ? { width: "100%", aspectRatio: 16 / 9 }
    : { width: SMALL_SIZE.width, height: SMALL_SIZE.height };

  return (
    <View
      style={[
        styles.container,
        containerSizing,
        {
          backgroundColor: colors.surfaceLight,
          borderColor: isActive ? colors.live : colors.border,
        },
        style,
      ]}
    >
      {Platform.OS === "web" ? (
        <WebVideoSurface videoRef={videoRef} hasStream={isActive} />
      ) : (
        <NativePlaceholder />
      )}

      {!isActive ? (
        <View style={styles.offOverlay} pointerEvents="none">
          <Ionicons
            name="videocam-off-outline"
            size={isLarge ? 28 : 18}
            color={colors.textMuted}
          />
          <Text
            style={[
              styles.offLabel,
              {
                color: colors.textSecondary,
                fontSize: isLarge ? FontSize.sm : FontSize.xs,
              },
            ]}
          >
            Camera off
          </Text>
        </View>
      ) : null}

      {/* Top-left: label chip + pulsing LIVE dot when streaming. */}
      {label || isActive ? (
        <View
          style={[
            styles.labelChip,
            {
              backgroundColor: colors.surfaceLight + "E0",
              borderColor: colors.border,
            },
          ]}
          pointerEvents="none"
        >
          <LiveIndicator active={isActive} />
          {label ? (
            <Text
              style={[styles.labelText, { color: colors.text }]}
              numberOfLines={1}
            >
              {label}
            </Text>
          ) : null}
        </View>
      ) : null}

      {/* Top-right: optional dismiss (small tiles only). */}
      {dismissible ? (
        <Pressable
          onPress={() => setHidden(true)}
          hitSlop={8}
          style={({ pressed }) => [
            styles.dismissBtn,
            {
              backgroundColor: colors.surfaceLight + "E0",
              borderColor: colors.border,
              opacity: pressed ? 0.6 : 1,
            },
          ]}
          accessibilityLabel="Hide self-view"
        >
          <Ionicons name="close" size={12} color={colors.textSecondary} />
        </Pressable>
      ) : null}

      {/* Bottom-right: dev-only counters. */}
      {stats ? (
        <View
          style={[
            styles.statsChip,
            {
              backgroundColor: colors.surfaceLight + "E0",
              borderColor: colors.border,
            },
          ]}
          pointerEvents="none"
        >
          <Text style={[styles.statsText, { color: colors.textSecondary }]}>
            {`Frames ${stats.framesSent} · Audio ${stats.audioChunksSent}`}
          </Text>
        </View>
      ) : null}
    </View>
  );
}

// ---------------------------------------------------------------------------
// Web video surface — thin wrapper around a native <video> element.
// ---------------------------------------------------------------------------

function WebVideoSurface({
  videoRef,
  hasStream,
}: {
  videoRef: React.MutableRefObject<HTMLVideoElement | null>;
  hasStream: boolean;
}) {
  // React Native Web passes through arbitrary DOM tags via createElement, but
  // not HTMLVideoElement refs. We bypass RN and render the raw element so
  // ``srcObject`` + ``playsInline`` behave as native browsers expect.
  return React.createElement("video", {
    ref: videoRef,
    autoPlay: true,
    muted: true,
    playsInline: true,
    // Force-hide the controls; this is a passive preview.
    controls: false,
    style: {
      width: "100%",
      height: "100%",
      objectFit: "cover" as const,
      // Mirror the self-view like every other video app — feels more natural.
      transform: "scaleX(-1)" as const,
      display: hasStream ? "block" : "none",
      backgroundColor: "transparent",
    },
  });
}

// ---------------------------------------------------------------------------
// Native placeholder — expo-camera support is a later commit.
// ---------------------------------------------------------------------------

function NativePlaceholder() {
  const { colors } = useTheme();
  return (
    <View style={styles.nativePlaceholder} pointerEvents="none">
      <Ionicons name="phone-portrait-outline" size={24} color={colors.textMuted} />
      <Text
        style={[styles.nativePlaceholderText, { color: colors.textSecondary }]}
        numberOfLines={2}
      >
        Preview available on web
      </Text>
    </View>
  );
}

// ---------------------------------------------------------------------------
// Styles
// ---------------------------------------------------------------------------

const styles = StyleSheet.create({
  container: {
    borderRadius: BorderRadius.md,
    borderWidth: 2,
    overflow: "hidden",
    // RN-web maps this to a real CSS box-shadow; native silently ignores.
    shadowColor: "#000",
    shadowOffset: { width: 0, height: 2 },
    shadowOpacity: 0.15,
    shadowRadius: 6,
    elevation: 3,
    position: "relative",
  },
  offOverlay: {
    position: "absolute",
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    alignItems: "center",
    justifyContent: "center",
    gap: Spacing.xs,
  },
  offLabel: {
    fontWeight: "600",
  },
  labelChip: {
    position: "absolute",
    top: Spacing.xs,
    left: Spacing.xs,
    flexDirection: "row",
    alignItems: "center",
    gap: Spacing.xs,
    paddingHorizontal: Spacing.sm,
    paddingVertical: 3,
    borderRadius: BorderRadius.pill,
    borderWidth: 1,
    maxWidth: "70%",
  },
  labelText: {
    fontSize: FontSize.xs,
    fontWeight: "700",
    letterSpacing: 0.3,
  },
  dismissBtn: {
    position: "absolute",
    top: Spacing.xs,
    right: Spacing.xs,
    width: 22,
    height: 22,
    borderRadius: 11,
    borderWidth: 1,
    alignItems: "center",
    justifyContent: "center",
  },
  statsChip: {
    position: "absolute",
    bottom: Spacing.xs,
    right: Spacing.xs,
    paddingHorizontal: Spacing.sm,
    paddingVertical: 2,
    borderRadius: BorderRadius.sm,
    borderWidth: 1,
  },
  statsText: {
    fontSize: FontSize.xs,
    fontWeight: "600",
  },
  nativePlaceholder: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
    gap: Spacing.xs,
    paddingHorizontal: Spacing.md,
  },
  nativePlaceholderText: {
    fontSize: FontSize.xs,
    fontWeight: "500",
    textAlign: "center",
  },
});
