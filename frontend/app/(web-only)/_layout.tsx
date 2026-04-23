/**
 * Web-only route group — mirrors (tabs) shell so Analytics renders inside the
 * WebShell sidebar but only on web.
 *
 * On native we still render a bare Stack (no crash) even though there's no
 * navigation entry-point, so that users who deep-link into it don't get stuck.
 */
import React from "react";
import { Platform } from "react-native";
import { Slot, Stack } from "expo-router";

import { WebShell } from "../../navigation/WebShell";

export default function WebOnlyLayout() {
  if (Platform.OS === "web") {
    return (
      <WebShell>
        <Slot />
      </WebShell>
    );
  }
  return <Stack screenOptions={{ headerShown: false }} />;
}
