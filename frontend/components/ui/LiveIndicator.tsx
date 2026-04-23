/**
 * LiveIndicator — pulsing red dot that signals "session is live".
 *
 * Used by:
 *   - chat.tsx (Go Live card)
 *   - live.tsx (header + camera feed tiles)
 *   - MobileShell/WebShell (tab badges)
 */
import React, { useEffect, useRef } from "react";
import { Animated, Easing, StyleSheet, Text, View } from "react-native";

import { Spacing, FontSize } from "../../lib/constants";
import { useTheme } from "../../contexts/ThemeContext";

interface Props {
  active: boolean;
  label?: string;
  size?: number;
}

export function LiveIndicator({ active, label, size = 10 }: Props) {
  const { colors } = useTheme();
  const pulse = useRef(new Animated.Value(1)).current;

  useEffect(() => {
    if (!active) {
      pulse.setValue(1);
      return;
    }
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(pulse, {
          toValue: 0.35,
          duration: 600,
          easing: Easing.inOut(Easing.ease),
          useNativeDriver: true,
        }),
        Animated.timing(pulse, {
          toValue: 1,
          duration: 600,
          easing: Easing.inOut(Easing.ease),
          useNativeDriver: true,
        }),
      ])
    );
    loop.start();
    return () => loop.stop();
  }, [active, pulse]);

  const dotColor = active ? colors.live : colors.textMuted;

  return (
    <View style={styles.row}>
      <Animated.View
        style={[
          styles.dot,
          {
            backgroundColor: dotColor,
            width: size,
            height: size,
            borderRadius: size / 2,
            opacity: active ? pulse : 1,
          },
        ]}
      />
      {label ? (
        <Text
          style={[
            styles.label,
            { color: active ? colors.live : colors.textSecondary },
          ]}
        >
          {label}
        </Text>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: "row",
    alignItems: "center",
    gap: Spacing.xs,
  },
  dot: {},
  label: {
    fontSize: FontSize.xs,
    fontWeight: "600",
    letterSpacing: 0.5,
    textTransform: "uppercase",
  },
});
