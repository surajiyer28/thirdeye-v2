/**
 * Push registration — platform-split FCM flow.
 *
 * Web:
 *   - Dynamically imports firebase/app + firebase/messaging so native Metro
 *     never tries to bundle them.
 *   - Requires the EXPO_PUBLIC_FIREBASE_* env vars to be filled in (see
 *     .env.example). If any required piece is missing we log a clear
 *     "[push] web config incomplete, skipping" line and return null.
 *   - Registers /firebase-messaging-sw.js as the messaging service worker.
 *
 * Native (iOS / Android):
 *   - Dynamically imports expo-notifications; if the module is missing we
 *     degrade silently.
 *   - Requests permission and grabs the native device push token.
 *
 * Both paths call POST /api/v1/auth/fcm-token on success. Failures never
 * throw — the UI carries on whether or not push is wired up.
 */
import { Platform } from "react-native";

import * as api from "./api";

// firebase JS SDK is an optional peer dep — loaded only at runtime on web via
// a dynamic import. Module specifiers are indirected through string constants
// so tsc doesn't try to resolve them (which would fail in the native build
// where firebase isn't installed).
const FIREBASE_APP_MODULE = "firebase/app";
const FIREBASE_MESSAGING_MODULE = "firebase/messaging";

export type PushPlatform = "web" | "ios" | "android";

export type PushPermission =
  | NotificationPermission
  | "unsupported";

interface WebFirebaseConfig {
  apiKey: string;
  authDomain: string;
  projectId: string;
  storageBucket: string;
  messagingSenderId: string;
  appId: string;
  vapidKey: string;
}

// ---------------------------------------------------------------------------
// Support detection
// ---------------------------------------------------------------------------

function isWebPushSupported(): boolean {
  return (
    Platform.OS === "web" &&
    typeof window !== "undefined" &&
    typeof navigator !== "undefined" &&
    "Notification" in window &&
    "serviceWorker" in navigator
  );
}

function readWebConfig(): WebFirebaseConfig | null {
  const env =
    typeof process !== "undefined" && process.env
      ? (process.env as Record<string, string | undefined>)
      : {};
  const cfg: WebFirebaseConfig = {
    apiKey: env.EXPO_PUBLIC_FIREBASE_API_KEY || "",
    authDomain: env.EXPO_PUBLIC_FIREBASE_AUTH_DOMAIN || "",
    projectId: env.EXPO_PUBLIC_FIREBASE_PROJECT_ID || "",
    storageBucket: env.EXPO_PUBLIC_FIREBASE_STORAGE_BUCKET || "",
    messagingSenderId: env.EXPO_PUBLIC_FIREBASE_MESSAGING_SENDER_ID || "",
    appId: env.EXPO_PUBLIC_FIREBASE_APP_ID || "",
    vapidKey: env.EXPO_PUBLIC_FIREBASE_VAPID_KEY || "",
  };
  const required: Array<keyof WebFirebaseConfig> = [
    "apiKey",
    "projectId",
    "messagingSenderId",
    "appId",
    "vapidKey",
  ];
  for (const k of required) {
    if (!cfg[k]) return null;
  }
  return cfg;
}

// ---------------------------------------------------------------------------
// Permission
// ---------------------------------------------------------------------------

export async function requestPushPermission(): Promise<PushPermission> {
  if (Platform.OS === "web") {
    if (!isWebPushSupported()) return "unsupported";
    try {
      const perm = await Notification.requestPermission();
      return perm;
    } catch (e) {
      console.warn("[push] web permission request failed:", e);
      return "denied";
    }
  }

  try {
    // Native — expo-notifications is optional at import time.
    const notifications = await importExpoNotifications();
    if (!notifications) return "unsupported";
    const existing = await notifications.getPermissionsAsync();
    if (existing.granted) return "granted";
    const req = await notifications.requestPermissionsAsync();
    return req.granted ? "granted" : "denied";
  } catch (e) {
    console.warn("[push] native permission request failed:", e);
    return "denied";
  }
}

// ---------------------------------------------------------------------------
// Token
// ---------------------------------------------------------------------------

export async function getPushToken(): Promise<
  { token: string; platform: PushPlatform } | null
> {
  if (Platform.OS === "web") {
    return getWebPushToken();
  }
  return getNativePushToken();
}

async function getWebPushToken(): Promise<
  { token: string; platform: "web" } | null
> {
  if (!isWebPushSupported()) {
    console.log("[push] web not supported on this browser");
    return null;
  }
  const cfg = readWebConfig();
  if (!cfg) {
    console.log("[push] web config incomplete, skipping");
    return null;
  }

  try {
    const { initializeApp, getApps, getApp } = await import(
      /* @vite-ignore */ FIREBASE_APP_MODULE
    );
    const { getMessaging, getToken, isSupported } = await import(
      /* @vite-ignore */ FIREBASE_MESSAGING_MODULE
    );

    const supported = await isSupported().catch(() => false);
    if (!supported) {
      console.log("[push] firebase/messaging not supported here, skipping");
      return null;
    }

    const app = getApps().length > 0 ? getApp() : initializeApp(cfg);

    const registration = await navigator.serviceWorker.register(
      "/firebase-messaging-sw.js"
    );
    const messaging = getMessaging(app);
    const token = await getToken(messaging, {
      vapidKey: cfg.vapidKey,
      serviceWorkerRegistration: registration,
    });
    if (!token) {
      console.log("[push] getToken returned empty — permission denied?");
      return null;
    }
    return { token, platform: "web" };
  } catch (e) {
    console.warn("[push] web token fetch failed:", e);
    return null;
  }
}

async function getNativePushToken(): Promise<
  { token: string; platform: "ios" | "android" } | null
> {
  const notifications = await importExpoNotifications();
  if (!notifications) {
    console.log("[push] expo-notifications missing, skipping");
    return null;
  }
  try {
    const existing = await notifications.getPermissionsAsync();
    const granted =
      existing.granted ||
      (await notifications.requestPermissionsAsync()).granted;
    if (!granted) {
      console.log("[push] native permission denied");
      return null;
    }
    const res = await notifications.getDevicePushTokenAsync();
    if (!res?.data) {
      console.log("[push] getDevicePushTokenAsync returned no data");
      return null;
    }
    const platform: "ios" | "android" =
      Platform.OS === "ios" ? "ios" : "android";
    return { token: String(res.data), platform };
  } catch (e) {
    console.warn("[push] native token fetch failed:", e);
    return null;
  }
}

// ---------------------------------------------------------------------------
// Register / unregister
// ---------------------------------------------------------------------------

export async function registerPushToken(): Promise<boolean> {
  try {
    const perm = await requestPushPermission();
    if (perm !== "granted" && perm !== "unsupported") {
      console.log(`[push] permission not granted (${perm})`);
      return false;
    }
    const pair = await getPushToken();
    if (!pair) return false;
    await api.registerFcmToken(pair.token, pair.platform);
    console.log(
      `[push] registered ${pair.platform} token ${pair.token.slice(0, 12)}…`
    );
    return true;
  } catch (e) {
    console.warn("[push] registerPushToken failed:", e);
    return false;
  }
}

export async function unregisterPushToken(): Promise<void> {
  try {
    await api.unregisterFcmToken().catch(() => undefined);
  } catch (e) {
    console.warn("[push] unregister API call failed:", e);
  }
  if (Platform.OS === "web") {
    try {
      const { getApps, getApp } = await import(
        /* @vite-ignore */ FIREBASE_APP_MODULE
      );
      const { getMessaging, deleteToken, isSupported } = await import(
        /* @vite-ignore */ FIREBASE_MESSAGING_MODULE
      );
      const supported = await isSupported().catch(() => false);
      if (!supported || getApps().length === 0) return;
      await deleteToken(getMessaging(getApp())).catch(() => undefined);
    } catch {
      // Firebase SDK may not be present — ignore.
    }
  }
}

// ---------------------------------------------------------------------------
// Internal helpers
// ---------------------------------------------------------------------------

/**
 * Dynamically import expo-notifications. Returns null when the package is
 * unavailable (e.g. a trimmed native build) or the import throws at runtime.
 * The `any` cast is intentional — the dynamic specifier is deliberately
 * opaque so Metro's web bundle can tree-shake it out.
 */
async function importExpoNotifications(): Promise<any | null> {
  if (Platform.OS === "web") return null;
  try {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const mod: any = await import("expo-notifications");
    return mod?.default ?? mod;
  } catch (e) {
    console.warn("[push] expo-notifications import failed:", e);
    return null;
  }
}
