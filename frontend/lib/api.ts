/**
 * Third Eye V2 HTTP API client.
 *
 * - Base URL read from `process.env.EXPO_PUBLIC_API_URL`.
 * - JWT is injected automatically from AsyncStorage on every request.
 * - Callers never handle tokens manually.
 *
 * Endpoint coverage mirrors Section 8.2 of docs/thirdeye_v2_plan.md.
 */
import AsyncStorage from "@react-native-async-storage/async-storage";
import { Platform } from "react-native";

import type {
  Alert,
  AlertList,
  CaptureSession,
  CaptureSessionList,
  ChatResponse,
  ConversationHistory,
  LoginRequest,
  Memory,
  MemoryList,
  MonitoringTask,
  MonitoringTaskCreate,
  MonitoringTaskCreateResponse,
  MonitoringTaskList,
  NotificationItem,
  NotificationList,
  PrivacyZone,
  QuietHoursSettings,
  RetentionPolicy,
  SearchResponse,
  SignupRequest,
  Source,
  SourceCreate,
  SourceUpdate,
  SystemStats,
  TimelineDay,
  TimelineStats,
  Token,
  UnreadCount,
  UploadResponse,
  User,
} from "./types";

// ---------------------------------------------------------------------------
// Configuration
// ---------------------------------------------------------------------------

export const TOKEN_STORAGE_KEY = "thirdeye_token";

export const API_BASE_URL: string =
  (typeof process !== "undefined" && process.env.EXPO_PUBLIC_API_URL) ||
  "http://localhost:8080";

const API_PREFIX = "/api/v1";

// ---------------------------------------------------------------------------
// Token helpers — exported so AuthContext can clear on logout.
// ---------------------------------------------------------------------------

export async function getToken(): Promise<string | null> {
  try {
    return await AsyncStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export async function setToken(token: string): Promise<void> {
  try {
    await AsyncStorage.setItem(TOKEN_STORAGE_KEY, token);
  } catch {
    // Best effort — if storage is unavailable we'll just stay logged-out
    // across reloads.
  }
}

export async function clearToken(): Promise<void> {
  try {
    await AsyncStorage.removeItem(TOKEN_STORAGE_KEY);
  } catch {
    // no-op
  }
}

// ---------------------------------------------------------------------------
// Low-level request helpers
// ---------------------------------------------------------------------------

export class ApiError extends Error {
  status: number;
  body: string;
  constructor(status: number, body: string) {
    super(`${status}: ${body || "request failed"}`);
    this.status = status;
    this.body = body;
  }
}

async function buildHeaders(extra?: HeadersInit): Promise<HeadersInit> {
  const headers: Record<string, string> = {};
  if (extra) Object.assign(headers, extra as Record<string, string>);
  const token = await getToken();
  if (token) headers["Authorization"] = `Bearer ${token}`;
  return headers;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${API_BASE_URL}${API_PREFIX}${path}`;
  const headers = await buildHeaders(init?.headers);
  const res = await fetch(url, { ...init, headers });

  if (!res.ok) {
    const body = await res.text().catch(() => "");
    throw new ApiError(res.status, body);
  }

  if (res.status === 204) {
    return undefined as unknown as T;
  }

  const contentType = res.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    return (await res.json()) as T;
  }
  return (await res.text()) as unknown as T;
}

function get<T>(path: string): Promise<T> {
  return request<T>(path, { method: "GET" });
}

async function postJson<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
}

async function patchJson<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
}

function del<T = void>(path: string): Promise<T> {
  return request<T>(path, { method: "DELETE" });
}

async function toFormFile(
  uri: string,
  mimeType: string,
  fileName: string
): Promise<Blob | File> {
  if (Platform.OS === "web") {
    const res = await fetch(uri);
    const blob = await res.blob();
    return new File([blob], fileName, { type: mimeType });
  }
  return { uri, type: mimeType, name: fileName } as unknown as Blob;
}

// ---------------------------------------------------------------------------
// WebSocket URL helper (used by Phase 6 hooks)
// ---------------------------------------------------------------------------

export async function wsUrl(
  channel:
    | "live"
    | "feed"
    | "alerts"
    | "monitoring"
    | "system"
    | "capture"
): Promise<string> {
  const base = API_BASE_URL.replace(/^http/, "ws");
  const token = await getToken();
  const qs = token ? `?token=${encodeURIComponent(token)}` : "";
  return `${base}/ws/${channel}${qs}`;
}

// ---------------------------------------------------------------------------
// Auth
// ---------------------------------------------------------------------------

export const signup = (body: SignupRequest) =>
  postJson<User>("/auth/signup", body);

export const login = (body: LoginRequest) =>
  postJson<Token>("/auth/login", body);

export const verifyEmail = (token: string) =>
  get<{ detail?: string; message?: string; [k: string]: unknown }>(
    `/auth/verify-email?token=${encodeURIComponent(token)}`
  );

export const resendVerification = (email: string) =>
  postJson<{ message?: string }>("/auth/resend-verify", { email });

export const me = () => get<User>("/auth/me");

export const logout = () => postJson<void>("/auth/logout");

export const registerFcmToken = (
  token: string,
  platform: "web" | "ios" | "android"
) => postJson<{ ok: boolean }>("/auth/fcm-token", { token, platform });

export const unregisterFcmToken = () => del<void>("/auth/fcm-token");

// ---------------------------------------------------------------------------
// Sources
// ---------------------------------------------------------------------------

export const listSources = () => get<Source[]>("/sources");

export const createSource = (body: SourceCreate) =>
  postJson<Source>("/sources", body);

export const updateSource = (id: string, body: SourceUpdate) =>
  patchJson<Source>(`/sources/${id}`, body);

export const deleteSource = (id: string) => del<void>(`/sources/${id}`);

export const startSource = (id: string) =>
  postJson<{ status: string }>(`/sources/${id}/start`);

export const stopSource = (id: string) =>
  postJson<{ status: string }>(`/sources/${id}/stop`);

// ---------------------------------------------------------------------------
// Capture
// ---------------------------------------------------------------------------

type LocationCtx = { place_name?: string; gps_lat?: number; gps_lng?: number };

export async function uploadAudio(
  fileUri: string,
  ctx?: LocationCtx
): Promise<UploadResponse> {
  const form = new FormData();
  form.append("file", (await toFormFile(fileUri, "audio/wav", "audio.wav")) as Blob);
  if (ctx?.place_name) form.append("place_name", ctx.place_name);
  if (ctx?.gps_lat != null) form.append("gps_lat", String(ctx.gps_lat));
  if (ctx?.gps_lng != null) form.append("gps_lng", String(ctx.gps_lng));
  return request<UploadResponse>("/capture/upload/audio", {
    method: "POST",
    body: form,
  });
}

export async function uploadImage(
  fileUris: string[],
  ctx?: LocationCtx
): Promise<UploadResponse> {
  const form = new FormData();
  for (let i = 0; i < fileUris.length; i++) {
    form.append(
      "files",
      (await toFormFile(fileUris[i], "image/jpeg", `image_${i}.jpg`)) as Blob
    );
  }
  if (ctx?.place_name) form.append("place_name", ctx.place_name);
  if (ctx?.gps_lat != null) form.append("gps_lat", String(ctx.gps_lat));
  if (ctx?.gps_lng != null) form.append("gps_lng", String(ctx.gps_lng));
  return request<UploadResponse>("/capture/upload/image", {
    method: "POST",
    body: form,
  });
}

export async function uploadVideo(
  fileUri: string,
  ctx?: LocationCtx
): Promise<UploadResponse> {
  const form = new FormData();
  form.append("file", (await toFormFile(fileUri, "video/mp4", "video.mp4")) as Blob);
  if (ctx?.place_name) form.append("place_name", ctx.place_name);
  if (ctx?.gps_lat != null) form.append("gps_lat", String(ctx.gps_lat));
  if (ctx?.gps_lng != null) form.append("gps_lng", String(ctx.gps_lng));
  return request<UploadResponse>("/capture/upload/video", {
    method: "POST",
    body: form,
  });
}

export async function startRecording(
  ctx?: LocationCtx
): Promise<{ session_id: string; status: string }> {
  const params = new URLSearchParams();
  if (ctx?.place_name) params.set("place_name", ctx.place_name);
  if (ctx?.gps_lat != null) params.set("gps_lat", String(ctx.gps_lat));
  if (ctx?.gps_lng != null) params.set("gps_lng", String(ctx.gps_lng));
  const qs = params.toString();
  return postJson(`/capture/record/start${qs ? `?${qs}` : ""}`);
}

export async function stopRecording(
  sessionId: string,
  fileUri: string
): Promise<UploadResponse> {
  const form = new FormData();
  form.append(
    "file",
    (await toFormFile(fileUri, "audio/wav", "recording.wav")) as Blob
  );
  return request<UploadResponse>(`/capture/record/stop/${sessionId}`, {
    method: "POST",
    body: form,
  });
}

export const listCaptureSessions = (limit = 20, offset = 0) =>
  get<CaptureSessionList>(
    `/capture/sessions?limit=${limit}&offset=${offset}`
  );

export const getCaptureSession = (id: string) =>
  get<CaptureSession>(`/capture/sessions/${id}`);

// ---------------------------------------------------------------------------
// Monitoring
// ---------------------------------------------------------------------------

export const listMonitoringTasks = () =>
  get<MonitoringTaskList>("/monitoring/tasks");

export const getMonitoringTask = (id: string) =>
  get<MonitoringTask>(`/monitoring/tasks/${id}`);

export const createMonitoringTask = (body: MonitoringTaskCreate) =>
  postJson<MonitoringTaskCreateResponse>("/monitoring/tasks", body);

export const updateMonitoringTask = (
  id: string,
  body: Partial<MonitoringTask>
) => patchJson<MonitoringTask>(`/monitoring/tasks/${id}`, body);

export const deleteMonitoringTask = (id: string) =>
  del<void>(`/monitoring/tasks/${id}`);

export const stopMonitoringTask = (id: string) =>
  postJson<MonitoringTask>(`/monitoring/tasks/${id}/stop`);

// ---------------------------------------------------------------------------
// Conversation (text chat mode B + history)
// ---------------------------------------------------------------------------

export const chat = (message: string, conversationId?: string) =>
  postJson<ChatResponse>("/chat", {
    message,
    conversation_id: conversationId,
  });

export const getChatHistory = (conversationId: string) =>
  get<ConversationHistory>(`/chat/history/${conversationId}`);

export const deleteChatHistory = (conversationId: string) =>
  del<void>(`/chat/history/${conversationId}`);

// ---------------------------------------------------------------------------
// Memories / timeline / search
// ---------------------------------------------------------------------------

export const listMemories = (page = 1, pageSize = 20) =>
  get<MemoryList>(`/memories?page=${page}&page_size=${pageSize}`);

export const getMemory = (id: string) => get<Memory>(`/memories/${id}`);

export const deleteMemory = (id: string) => del<void>(`/memories/${id}`);

export const getTimeline = (days = 7) =>
  get<TimelineDay[]>(`/timeline?days=${days}`);

export const getTimelineStats = () => get<TimelineStats>("/timeline/stats");

export const search = (query: string, topK = 10) =>
  get<SearchResponse>(
    `/search?q=${encodeURIComponent(query)}&top_k=${topK}`
  );

// ---------------------------------------------------------------------------
// Alerts & notifications
// ---------------------------------------------------------------------------

export const listAlerts = (opts?: { severity?: string; limit?: number }) => {
  const params = new URLSearchParams();
  if (opts?.severity) params.set("severity", opts.severity);
  if (opts?.limit != null) params.set("limit", String(opts.limit));
  const qs = params.toString();
  return get<AlertList>(`/alerts${qs ? `?${qs}` : ""}`);
};

export const getUnreadAlertCount = () =>
  get<UnreadCount>("/alerts/unread-count");

export const acknowledgeAlert = (id: string) =>
  postJson<Alert>(`/alerts/${id}/acknowledge`);

export const dismissAlert = (id: string) =>
  postJson<void>(`/alerts/${id}/dismiss`);

export const clearAllAlerts = () => del<void>("/alerts/clear-all");

export const listNotifications = () =>
  get<NotificationList>("/notifications");

export const dismissNotification = (id: string) =>
  postJson<void>(`/notifications/${id}/dismiss`);

// ---------------------------------------------------------------------------
// Privacy
// ---------------------------------------------------------------------------

export const listPrivacyZones = () => get<PrivacyZone[]>("/privacy/zones");

export const createPrivacyZone = (zone: {
  name: string;
  gps_lat: number;
  gps_lng: number;
  radius_metres?: number;
}) => postJson<PrivacyZone>("/privacy/zones", zone);

export const deletePrivacyZone = (id: string) =>
  del<void>(`/privacy/zones/${id}`);

// Backend returns null when quiet hours were never configured; clients must
// handle that as "unset" rather than "missing", so the type is nullable.
export const getQuietHours = () =>
  get<QuietHoursSettings | null>("/privacy/quiet-hours");

export const setQuietHours = (body: QuietHoursSettings) =>
  postJson<QuietHoursSettings>("/privacy/quiet-hours", body);

export const getRetention = () => get<RetentionPolicy>("/privacy/retention");

export const setRetention = (body: RetentionPolicy) =>
  postJson<RetentionPolicy>("/privacy/retention", body);

export const deleteAllData = () => del<void>("/privacy/all-data");

// ---------------------------------------------------------------------------
// System
// ---------------------------------------------------------------------------

export const getSystemStats = () => get<SystemStats>("/system/stats");

export async function getHealth(): Promise<{ status: string }> {
  const res = await fetch(`${API_BASE_URL}/health`);
  if (!res.ok) throw new ApiError(res.status, await res.text().catch(() => ""));
  return res.json();
}
