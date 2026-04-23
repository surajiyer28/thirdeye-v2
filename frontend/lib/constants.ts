/**
 * Layout primitives — spacing, font sizes, misc. numeric constants.
 *
 * Copied from recall-ai/mobile/lib/constants.ts.
 * Colors live in contexts/ThemeContext.tsx (ThirdEyeColors).
 */

export const Spacing = {
  xs: 4,
  sm: 8,
  md: 12,
  lg: 16,
  xl: 24,
  xxl: 32,
} as const;

export const FontSize = {
  xs: 11,
  sm: 13,
  md: 15,
  lg: 17,
  xl: 20,
  xxl: 28,
  title: 34,
} as const;

export const BorderRadius = {
  sm: 6,
  md: 10,
  lg: 14,
  xl: 20,
  pill: 999,
} as const;
