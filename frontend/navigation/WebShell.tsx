/**
 * WebShell — left-sidebar layout for web.
 *
 * Renders a persistent sidebar with nav items from Section 9.2 and wraps the
 * active route in a flex content area. Children are provided by expo-router
 * <Slot /> — the caller is (tabs)/_layout.web.tsx.
 */
import React from "react";
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { Ionicons } from "@expo/vector-icons";
import { usePathname, useRouter } from "expo-router";

import { useTheme } from "../contexts/ThemeContext";
import { useAuth } from "../contexts/AuthContext";
import { FontSize, Spacing } from "../lib/constants";

type IoniconName = keyof typeof Ionicons.glyphMap;

interface NavItem {
  label: string;
  href: string;
  icon: IoniconName;
  match?: RegExp;
}

const NAV_ITEMS: NavItem[] = [
  { label: "Chat", href: "/(tabs)/chat", icon: "chatbubbles-outline", match: /\/chat/ },
  { label: "Live", href: "/(tabs)/live", icon: "videocam-outline", match: /\/live/ },
  { label: "Timeline", href: "/(tabs)/timeline", icon: "time-outline", match: /\/timeline/ },
  { label: "Alerts", href: "/(tabs)/alerts", icon: "notifications-outline", match: /\/alerts/ },
  { label: "Monitor", href: "/(tabs)/monitor", icon: "eye-outline", match: /\/monitor/ },
  {
    label: "Analytics",
    href: "/(web-only)/analytics",
    icon: "bar-chart-outline",
    match: /\/analytics/,
  },
  { label: "Settings", href: "/settings", icon: "settings-outline", match: /\/settings/ },
];

interface Props {
  children: React.ReactNode;
}

export function WebShell({ children }: Props) {
  const { colors } = useTheme();
  const router = useRouter();
  const pathname = usePathname() ?? "";
  const { user, logout } = useAuth();

  const initials = React.useMemo(() => {
    const name = user?.full_name?.trim() || user?.email || "";
    if (!name) return "?";
    const parts = name.split(/[\s@]+/).filter(Boolean);
    const letters = parts.slice(0, 2).map((p) => p[0]?.toUpperCase() ?? "");
    return letters.join("") || "?";
  }, [user]);

  return (
    <View style={[styles.root, { backgroundColor: colors.background }]}>
      <View
        style={[
          styles.sidebar,
          {
            backgroundColor: colors.surface,
            borderRightColor: colors.border,
          },
        ]}
      >
        <View style={styles.brandRow}>
          <View style={[styles.brandDot, { backgroundColor: colors.primary }]} />
          <Text style={[styles.brand, { color: colors.text }]}>Third Eye</Text>
        </View>

        <ScrollView style={styles.navList} contentContainerStyle={{ gap: 2 }}>
          {NAV_ITEMS.map((item) => {
            const active = item.match ? item.match.test(pathname) : false;
            return (
              <Pressable
                key={item.href}
                onPress={() => router.push(item.href as never)}
                style={[
                  styles.navItem,
                  active && {
                    backgroundColor: colors.primaryLight,
                  },
                ]}
              >
                <Ionicons
                  name={item.icon}
                  size={18}
                  color={active ? colors.primary : colors.textSecondary}
                />
                <Text
                  style={[
                    styles.navLabel,
                    { color: active ? colors.primary : colors.text },
                    active && { fontWeight: "600" },
                  ]}
                >
                  {item.label}
                </Text>
              </Pressable>
            );
          })}
        </ScrollView>

        <View
          style={[
            styles.userRow,
            { borderTopColor: colors.border },
          ]}
        >
          <View
            style={[
              styles.avatar,
              { backgroundColor: colors.primary },
            ]}
          >
            <Text style={styles.avatarText}>{initials}</Text>
          </View>
          <View style={{ flex: 1 }}>
            <Text
              style={[styles.userName, { color: colors.text }]}
              numberOfLines={1}
            >
              {user?.full_name || user?.email || "Signed out"}
            </Text>
            {user ? (
              <Pressable onPress={logout}>
                <Text
                  style={[styles.signOut, { color: colors.textSecondary }]}
                >
                  Sign out
                </Text>
              </Pressable>
            ) : null}
          </View>
        </View>
      </View>

      <View style={styles.content}>{children}</View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
    flexDirection: "row",
    // @ts-expect-error — `minHeight: "100vh"` is valid on web only.
    minHeight: "100vh",
  },
  sidebar: {
    width: 240,
    borderRightWidth: 1,
    paddingVertical: Spacing.lg,
    paddingHorizontal: Spacing.md,
  },
  brandRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: Spacing.sm,
    paddingHorizontal: Spacing.sm,
    paddingBottom: Spacing.lg,
  },
  brandDot: { width: 10, height: 10, borderRadius: 5 },
  brand: {
    fontSize: FontSize.lg,
    fontWeight: "700",
  },
  navList: { flex: 1 },
  navItem: {
    flexDirection: "row",
    alignItems: "center",
    gap: Spacing.md,
    paddingHorizontal: Spacing.md,
    paddingVertical: 10,
    borderRadius: 8,
  },
  navLabel: { fontSize: FontSize.md },
  userRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: Spacing.sm,
    paddingTop: Spacing.md,
    marginTop: Spacing.md,
    borderTopWidth: 1,
  },
  avatar: {
    width: 32,
    height: 32,
    borderRadius: 16,
    alignItems: "center",
    justifyContent: "center",
  },
  avatarText: { color: "#fff", fontWeight: "700", fontSize: FontSize.sm },
  userName: { fontSize: FontSize.sm, fontWeight: "600" },
  signOut: { fontSize: FontSize.xs, marginTop: 2 },
  content: { flex: 1 },
});
