/**
 * Entry redirect.
 *
 * Decision matrix:
 *   - auth.loading                       → spinner
 *   - !user                              → /login
 *   - user && !onboarding_complete       → /(onboarding)
 *   - user && onboarding_complete        → /(tabs)/chat
 *
 * `onboarding_complete` is written to AsyncStorage by the permissions screen.
 */
import React, { useEffect, useState } from "react";
import { ActivityIndicator, StyleSheet, View } from "react-native";
import { router } from "expo-router";
import AsyncStorage from "@react-native-async-storage/async-storage";

import { useAuth } from "../contexts/AuthContext";
import { useTheme } from "../contexts/ThemeContext";

const ONBOARDING_KEY = "onboarding_complete";

export default function Index() {
  const { user, loading } = useAuth();
  const { colors } = useTheme();
  const [checkingOnboarding, setCheckingOnboarding] = useState(true);

  useEffect(() => {
    if (loading) return;

    let cancelled = false;
    (async () => {
      if (!user) {
        if (!cancelled) {
          setCheckingOnboarding(false);
          router.replace("/login");
        }
        return;
      }

      let done = "0";
      try {
        done = (await AsyncStorage.getItem(ONBOARDING_KEY)) ?? "0";
      } catch {
        // Treat storage errors as "not onboarded".
        done = "0";
      }

      if (cancelled) return;
      setCheckingOnboarding(false);

      if (done === "1") {
        router.replace("/(tabs)/chat");
      } else {
        router.replace("/(onboarding)");
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [user, loading]);

  return (
    <View style={[styles.root, { backgroundColor: colors.background }]}>
      <ActivityIndicator color={colors.primary} size="large" />
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, alignItems: "center", justifyContent: "center" },
});
