/**
 * CameraFeed — live frame tile for the Live screen grid.
 *
 * Renders the latest base64 frame from /ws/feed plus source name, status
 * badge and last-updated timestamp. When no frame has arrived yet the tile
 * shows a connecting/idle placeholder.
 */
import React, { useMemo } from "react";
import { Image, StyleSheet, Text, View, Pressable } from "react-native";

import { BorderRadius, FontSize, Spacing } from "../../lib/constants";
import { useTheme } from "../../contexts/ThemeContext";
import type { LiveFrame } from "../../hooks/useLive";
import type { Source } from "../../lib/types";

import { LiveIndicator } from "./LiveIndicator";

interface Props {
  source: Pick<Source, "id" | "name" | "source_type" | "is_active">;
  frame: LiveFrame | null | undefined;
  isLive: boolean;
  onPress?: () => void;
}

function formatRelative(ts: string): string {
  const then = Date.parse(ts);
  if (Number.isNaN(then)) return "";
  const delta = Math.max(0, Date.now() - then);
  if (delta < 2_000) return "just now";
  if (delta < 60_000) return `${Math.round(delta / 1000)}s ago`;
  if (delta < 3_600_000) return `${Math.round(delta / 60_000)}m ago`;
  return `${Math.round(delta / 3_600_000)}h ago`;
}

export function CameraFeed({ source, frame, isLive, onPress }: Props) {
  const { colors } = useTheme();

  const imageUri = useMemo(() => {
    if (!frame?.frame_b64) return null;
    return `data:image/jpeg;base64,${frame.frame_b64}`;
  }, [frame?.frame_b64]);

  const statusLabel = !isLive
    ? "Offline"
    : frame?.frame_b64
      ? "Live"
      : "Connecting…";

  const container = (
    <View
      style={[
        styles.tile,
        { backgroundColor: colors.surface, borderColor: colors.border },
      ]}
    >
      <View style={[styles.frameArea, { backgroundColor: "#000" }]}>
        {imageUri ? (
          <Image
            source={{ uri: imageUri }}
            style={StyleSheet.absoluteFill}
            resizeMode="cover"
          />
        ) : (
          <View style={styles.placeholder}>
            <Text style={[styles.placeholderText, { color: colors.textMuted }]}>
              {isLive ? "Waiting for frames…" : "Not streaming"}
            </Text>
          </View>
        )}
        <View style={styles.badgeTopLeft}>
          <LiveIndicator active={isLive && !!frame?.frame_b64} label={statusLabel} />
        </View>
      </View>

      <View style={styles.meta}>
        <Text numberOfLines={1} style={[styles.name, { color: colors.text }]}>
          {source.name || "Unnamed source"}
        </Text>
        <Text style={[styles.sub, { color: colors.textSecondary }]}>
          {source.source_type}
          {frame?.timestamp ? ` · ${formatRelative(frame.timestamp)}` : ""}
        </Text>
      </View>
    </View>
  );

  if (!onPress) return container;
  return (
    <Pressable onPress={onPress} style={({ pressed }) => [pressed && { opacity: 0.7 }]}>
      {container}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  tile: {
    borderWidth: 1,
    borderRadius: BorderRadius.lg,
    overflow: "hidden",
  },
  frameArea: {
    width: "100%",
    aspectRatio: 16 / 9,
    position: "relative",
  },
  placeholder: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
  },
  placeholderText: {
    fontSize: FontSize.sm,
    fontWeight: "500",
  },
  badgeTopLeft: {
    position: "absolute",
    top: Spacing.sm,
    left: Spacing.sm,
    backgroundColor: "rgba(0,0,0,0.55)",
    paddingHorizontal: Spacing.sm,
    paddingVertical: Spacing.xs,
    borderRadius: BorderRadius.pill,
  },
  meta: {
    paddingHorizontal: Spacing.md,
    paddingVertical: Spacing.sm,
    gap: 2,
  },
  name: {
    fontSize: FontSize.md,
    fontWeight: "600",
  },
  sub: {
    fontSize: FontSize.xs,
    fontWeight: "500",
  },
});
