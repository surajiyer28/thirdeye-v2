/**
 * Root layout.
 *
 * Single shared layout for web + native. It only provides contexts
 * (Theme, Auth, SafeArea) and mounts a Stack covering every top-level route
 * group. The shell (WebShell for web vs. MobileShell for native) is applied
 * one level down inside app/(tabs)/_layout.tsx and its `.web.tsx` variant.
 *
 * Route groups registered here:
 *   index           — splash/redirect (/)
 *   login, signup, verify-email
 *   settings        — shared stub
 *   (onboarding)    — welcome + permissions
 *   (tabs)          — main app tabs / web pages
 *   (web-only)      — analytics (web only)
 */
import React from "react";
import { Stack } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { GestureHandlerRootView } from "react-native-gesture-handler";
import { SafeAreaProvider } from "react-native-safe-area-context";

import { AuthProvider } from "../contexts/AuthContext";
import { ThemeProvider, useTheme } from "../contexts/ThemeContext";

function RootStack() {
  const { colors } = useTheme();
  return (
    <Stack
      screenOptions={{
        headerShown: false,
        contentStyle: { backgroundColor: colors.background },
      }}
    />
  );
}

export default function RootLayout() {
  return (
    <GestureHandlerRootView style={{ flex: 1 }}>
      <SafeAreaProvider>
        <ThemeProvider>
          <AuthProvider>
            <RootStack />
            <StatusBar style="dark" />
          </AuthProvider>
        </ThemeProvider>
      </SafeAreaProvider>
    </GestureHandlerRootView>
  );
}
