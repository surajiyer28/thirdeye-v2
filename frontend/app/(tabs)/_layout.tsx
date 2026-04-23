/**
 * Native (iOS / Android) layout for the (tabs) group — bottom tab bar.
 *
 * The web variant lives in `_layout.web.tsx` and uses WebShell instead.
 */
import React from "react";
import { MobileShell } from "../../navigation/MobileShell";

export default function TabsLayoutNative() {
  return <MobileShell />;
}
