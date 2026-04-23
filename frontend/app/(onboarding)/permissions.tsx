/**
 * Permissions onboarding screen.
 *
 * Adapted from recall-ai/mobile/app/(onboarding)/permissions.tsx. On proceed,
 * writes `onboarding_complete=1` to AsyncStorage and redirects to the app.
 */
import React, { useCallback, useEffect, useState } from "react";
import { Platform, Pressable, StyleSheet, Text, View } from "react-native";
import { useRouter } from "expo-router";
import { Ionicons } from "@expo/vector-icons";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { Audio } from "expo-av";
import * as Location from "expo-location";

import { useTheme } from "../../contexts/ThemeContext";
import { FontSize, Spacing } from "../../lib/constants";

type Status = "pending" | "granted" | "denied";

export default function PermissionsScreen() {
  const router = useRouter();
  const { colors } = useTheme();
  const [mic, setMic] = useState<Status>("pending");
  const [cam, setCam] = useState<Status>("pending");
  const [loc, setLoc] = useState<Status>("pending");

  useEffect(() => {
    (async () => {
      try {
        const { granted: micOk } = await Audio.getPermissionsAsync();
        if (micOk) setMic("granted");
      } catch {
        // no-op
      }
      try {
        const { granted: locOk } =
          await Location.getForegroundPermissionsAsync();
        if (locOk) setLoc("granted");
      } catch {
        // no-op
      }
      if (Platform.OS === "web") {
        try {
          const result = await navigator.permissions.query({
            name: "camera" as PermissionName,
          });
          if (result.state === "granted") setCam("granted");
        } catch {
          // Permissions API not supported — leave as pending.
        }
      }
    })();
  }, []);

  const requestMic = useCallback(async () => {
    try {
      const { granted } = await Audio.requestPermissionsAsync();
      setMic(granted ? "granted" : "denied");
    } catch {
      setMic("denied");
    }
  }, []);

  const requestCam = useCallback(async () => {
    if (Platform.OS === "web") {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({
          video: true,
        });
        stream.getTracks().forEach((t) => t.stop());
        setCam("granted");
      } catch {
        setCam("denied");
      }
    } else {
      // Native: camera permissions are requested by expo-camera on first use.
      setCam("granted");
    }
  }, []);

  const requestLoc = useCallback(async () => {
    try {
      const { granted } = await Location.requestForegroundPermissionsAsync();
      setLoc(granted ? "granted" : "denied");
    } catch {
      setLoc("denied");
    }
  }, []);

  const proceed = useCallback(async () => {
    try {
      await AsyncStorage.setItem("onboarding_complete", "1");
    } catch {
      // ignore; worst case the user sees this screen again next launch
    }
    router.replace("/(tabs)/chat");
  }, [router]);

  const statusColor = (status: Status) =>
    status === "granted"
      ? colors.success
      : status === "denied"
      ? colors.error
      : colors.textMuted;

  const perms: Array<{
    icon: React.ComponentProps<typeof Ionicons>["name"];
    label: string;
    status: Status;
    onRequest: () => void;
  }> = [
    { icon: "mic", label: "Microphone", status: mic, onRequest: requestMic },
    { icon: "camera", label: "Camera", status: cam, onRequest: requestCam },
    { icon: "location", label: "Location", status: loc, onRequest: requestLoc },
  ];

  return (
    <View style={[styles.container, { backgroundColor: colors.background }]}>
      <Text style={[styles.heading, { color: colors.text }]}>Permissions</Text>
      <Text style={[styles.sub, { color: colors.textSecondary }]}>
        Third Eye needs access to see and hear on your behalf. You control
        everything — nothing is captured until you press Go Live.
      </Text>

      <View style={styles.list}>
        {perms.map((perm) => (
          <Pressable
            key={perm.label}
            style={[styles.row, { backgroundColor: colors.surface, borderColor: colors.border }]}
            onPress={perm.status !== "granted" ? perm.onRequest : undefined}
          >
            <Ionicons name={perm.icon} size={22} color={colors.primary} />
            <Text style={[styles.rowLabel, { color: colors.text }]}>
              {perm.label}
            </Text>
            <Text style={[styles.rowStatus, { color: statusColor(perm.status) }]}>
              {perm.status === "granted"
                ? "Granted"
                : perm.status === "denied"
                ? "Denied"
                : "Tap to grant"}
            </Text>
          </Pressable>
        ))}
      </View>

      <Pressable
        style={[styles.button, { backgroundColor: colors.primary }]}
        onPress={proceed}
      >
        <Text style={styles.buttonText}>Continue</Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    padding: Spacing.xxl,
    justifyContent: "center",
    maxWidth: 600,
    alignSelf: "center",
    width: "100%",
  },
  heading: { fontSize: FontSize.xxl, fontWeight: "700" },
  sub: {
    fontSize: FontSize.md,
    marginTop: Spacing.md,
    lineHeight: 22,
  },
  list: { marginTop: Spacing.xxl, gap: Spacing.lg },
  row: {
    flexDirection: "row",
    alignItems: "center",
    borderRadius: 12,
    borderWidth: 1,
    padding: Spacing.lg,
    gap: Spacing.md,
  },
  rowLabel: { flex: 1, fontSize: FontSize.md, fontWeight: "600" },
  rowStatus: { fontSize: FontSize.sm },
  button: {
    borderRadius: 14,
    paddingVertical: Spacing.lg,
    alignItems: "center",
    marginTop: Spacing.xxl * 2,
  },
  buttonText: { color: "#fff", fontSize: FontSize.lg, fontWeight: "700" },
});
