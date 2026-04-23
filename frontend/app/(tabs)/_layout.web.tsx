/**
 * Web-only layout for (tabs) — wraps the active child route in WebShell.
 *
 * Critical: `Slot` MUST come from "expo-router" (NOT from "react") so that the
 * nested route is rendered and can be navigated into.
 */
import React from "react";
import { Slot } from "expo-router";

import { WebShell } from "../../navigation/WebShell";

export default function TabsLayoutWeb() {
  return (
    <WebShell>
      <Slot />
    </WebShell>
  );
}
