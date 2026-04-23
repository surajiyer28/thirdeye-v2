/**
 * ThirdEye theme context.
 *
 * Adapted from recall-ai/mobile/contexts/ThemeContext.tsx but using the light
 * ThirdEye palette from Section 9.1 of docs/thirdeye_v2_plan.md verbatim.
 *
 * The V2 design specifies a single light theme with no toggle (dark mode is
 * explicitly out of scope — see Section 13.3). The toggle() method is kept as
 * a no-op for future expansion so components migrated from RecallAI keep
 * compiling.
 */
import React, { createContext, useContext } from "react";

export const ThirdEyeColors = {
  // Backgrounds
  background: "#FFFFFF",
  surface: "#F9FAFB",
  surfaceLight: "#F3F4F6",
  surfaceBorder: "#E5E7EB",

  // Primary brand
  primary: "#2563EB",
  primaryHover: "#1D4ED8",
  primaryLight: "#EFF6FF",

  // Text
  text: "#111827",
  textSecondary: "#6B7280",
  textMuted: "#9CA3AF",

  // Borders
  border: "#E5E7EB",
  borderStrong: "#D1D5DB",

  // Semantic — alert severity
  critical: "#DC2626",
  criticalBg: "#FEF2F2",
  criticalBorder: "#FECACA",
  warning: "#D97706",
  warningBg: "#FFFBEB",
  info: "#2563EB",
  infoBg: "#EFF6FF",

  // Status
  success: "#16A34A",
  successBg: "#F0FDF4",
  error: "#DC2626",

  // Live indicator
  live: "#EF4444",
} as const;

export type ThemeColors = typeof ThirdEyeColors;

interface ThemeCtx {
  colors: ThemeColors;
  isDark: boolean;
  toggle: () => void;
}

const Ctx = createContext<ThemeCtx | null>(null);

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  const value: ThemeCtx = {
    colors: ThirdEyeColors,
    isDark: false,
    toggle: () => {
      // Dark mode explicitly deferred (plan section 13.3).
    },
  };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useTheme(): ThemeCtx {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useTheme must be inside ThemeProvider");
  return ctx;
}
