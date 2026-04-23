/**
 * TypeScript types for every backend response shape Third Eye V2 exposes.
 *
 * Mirrors backend/schemas/*.py. Whenever you change a Pydantic model, mirror
 * it here.
 */

// ---------------------------------------------------------------------------
// Auth
// ---------------------------------------------------------------------------

export interface User {
  id: string;
  email: string;
  full_name: string | null;
  is_active: boolean;
  is_verified: boolean;
  created_at: string;
  last_login: string | null;
}

export interface Token {
  access_token: string;
  token_type: "bearer";
}

export interface SignupRequest {
  email: string;
  password: string;
  full_name?: string;
}

export interface LoginRequest {
  email: string;
  password: string;
}

// ---------------------------------------------------------------------------
// Sources
// ---------------------------------------------------------------------------

export type SourceType = "phone" | "ip_camera" | "webcam" | "smart_glasses";
export type Pov = "first_person" | "fixed" | "unknown";

export interface FixedLocation {
  lat: number;
  lng: number;
}

export interface SourceCapabilities {
  has_audio: boolean;
  has_video: boolean;
  is_mobile: boolean;
  is_wearable: boolean;
  pov: Pov;
  fixed_location: FixedLocation | null;
}

export interface Source {
  id: string;
  user_id: string;
  name: string;
  source_type: SourceType;
  stream_url: string | null;
  capabilities: SourceCapabilities;
  is_active: boolean;
  created_at: string;
}

export interface SourceCreate {
  name: string;
  source_type: SourceType;
  stream_url?: string | null;
  capabilities: SourceCapabilities;
}

export interface SourceUpdate {
  name?: string;
  stream_url?: string | null;
  capabilities?: SourceCapabilities;
  is_active?: boolean;
}

// ---------------------------------------------------------------------------
// Monitoring
// ---------------------------------------------------------------------------

export type AlertSeverity = "CRITICAL" | "WARNING" | "INFO";

export interface ConfidenceConfig {
  single_source_threshold: number;
  cross_source_threshold: number;
  activity_threshold: number;
}

export interface AlertConfig {
  cooldown_seconds: number;
  severity: AlertSeverity;
  delivery: string[];
  message_template: string;
}

export interface ParsedTask {
  task_type: string;
  target: string;
  query_type: string;
  requires_baseline: boolean;
  baseline_description: string;
  expected_change: string;
  confidence_config: ConfidenceConfig;
  subgraph: string;
  alert_config: AlertConfig;
  understood_intent: string;
  confirmation: string;
}

export interface TaskScope {
  type: "all" | "specific" | "conditional";
  source_ids: string[];
}

export interface MonitoringTask {
  id: string;
  user_id: string;
  raw_command: string;
  parsed_task: ParsedTask;
  scope: TaskScope;
  is_persistent: boolean;
  status: "active" | "paused" | "completed" | "stopped";
  alert_cooldown_seconds: number;
  last_alerted_at: string | null;
  trigger_count: number;
  created_at: string;
  expires_at: string | null;
}

export interface MonitoringTaskCreate {
  command: string;
  scope?: TaskScope;
  is_persistent?: boolean;
}

export interface MonitoringTaskCreateResponse {
  task: MonitoringTask;
  confirmation: string;
  suggest_persistent: boolean;
  persistence_hint: string;
}

export interface MonitoringTaskList {
  tasks: MonitoringTask[];
  total: number;
}

// ---------------------------------------------------------------------------
// Chat
// ---------------------------------------------------------------------------

export interface ChatRequest {
  message: string;
  conversation_id?: string;
}

export interface SourceMemory {
  id: string;
  created_at?: string;
  place_name?: string;
  summary?: string;
  confidence?: string;
  source_id?: string;
  source_type?: string;
}

export type ConfidenceLevel = "low" | "medium" | "high";

export interface ChatResponse {
  answer: string;
  confidence: ConfidenceLevel;
  sources: SourceMemory[];
  follow_ups: string[];
  conversation_id: string;
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
  sources?: SourceMemory[];
  follow_ups?: string[];
  confidence?: ConfidenceLevel | string;
}

export interface ConversationTurn {
  role: "user" | "assistant";
  content: string;
  timestamp: string;
  memory_ids_used: string[];
}

export interface ConversationHistory {
  conversation_id: string;
  turns: ConversationTurn[];
  total: number;
}

// ---------------------------------------------------------------------------
// Memories / timeline / search
// ---------------------------------------------------------------------------

export interface EntityBrief {
  id: string;
  type: string;
  value: string;
  resolved_id?: string;
}

export interface Memory {
  id: string;
  session_id: string;
  user_id: string;
  source_id?: string;
  source_type?: string;
  tier?: number;
  transcript?: string;
  summary?: string;
  image_refs?: Record<string, unknown>;
  duration_sec?: number;
  noise_level?: string;
  capture_trigger?: string;
  created_at: string;
  entities: EntityBrief[];
}

export interface MemoryList {
  memories: Memory[];
  total: number;
  page: number;
  page_size: number;
}

export interface TimelineEntry {
  id: string;
  summary?: string;
  created_at: string;
  source_type?: string;
  tier?: number;
  place_name?: string;
}

export interface TimelineDay {
  date: string;
  entries: TimelineEntry[];
}

export interface TimelineStats {
  total_memories: number;
  memories_today: number;
  memories_this_week: number;
  tier_breakdown: Record<string, number>;
}

export interface SearchResult {
  memory_id: string;
  rrf_score: number;
  confidence: string;
  channel_count: number;
  sources: string[];
  vector_distance: number;
  memory?: Memory;
}

export interface SearchResponse {
  query: string;
  results: SearchResult[];
  total: number;
}

// ---------------------------------------------------------------------------
// Capture
// ---------------------------------------------------------------------------

export interface CaptureSession {
  id: string;
  user_id: string;
  source_id?: string;
  trigger: string;
  status: string;
  started_at: string;
  ended_at?: string | null;
  place_name?: string | null;
  gps_lat?: number | null;
  gps_lng?: number | null;
  source_device?: string | null;
}

export interface CaptureSessionList {
  sessions: CaptureSession[];
  total: number;
}

export interface UploadResponse {
  session_id: string;
  status: string;
  message: string;
  jobs_queued: string[];
  triage_tier?: number | null;
  routing_decision?: string | null;
}

// ---------------------------------------------------------------------------
// Alerts & notifications
// ---------------------------------------------------------------------------

export interface Alert {
  id: string;
  user_id: string;
  task_id: string | null;
  source_id: string | null;
  severity: AlertSeverity;
  title: string;
  message: string;
  frame_url: string | null;
  frame_base64: string | null;
  detected_objects: string[] | null;
  is_read: boolean;
  is_dismissed: boolean;
  acknowledged_at: string | null;
  created_at: string;
}

export interface AlertList {
  alerts: Alert[];
  total: number;
}

export interface UnreadCount {
  unread: number;
}

export interface NotificationItem {
  id: string;
  user_id: string;
  trigger_event: string;
  message: string;
  memory_ids?: string[] | null;
  is_read: boolean;
  delivered: boolean;
  created_at: string;
}

export interface NotificationList {
  notifications: NotificationItem[];
  total: number;
}

export interface WsNotificationMessage {
  type: "notification";
  timestamp: string;
  notification: NotificationItem;
}

// ---------------------------------------------------------------------------
// Privacy
// ---------------------------------------------------------------------------

export interface PrivacyZone {
  id: string;
  user_id: string;
  name: string;
  gps_lat: number;
  gps_lng: number;
  radius_metres: number;
}

export interface QuietHoursSettings {
  enabled: boolean;
  start: string; // "HH:MM"
  end: string;   // "HH:MM"
}

export interface RetentionPolicy {
  casual_days: number;
  important_days: number;
  never_delete_tier1: boolean;
}

// ---------------------------------------------------------------------------
// System
// ---------------------------------------------------------------------------

export interface SystemStats {
  total_users?: number;
  total_memories?: number;
  total_sources?: number;
  total_alerts?: number;
  [key: string]: unknown;
}

// ---------------------------------------------------------------------------
// WebSocket event payloads
// ---------------------------------------------------------------------------

export interface WsFeedMessage {
  type: "live_feed_update";
  camera_id?: string;
  source_id?: string;
  frame_b64?: string;
  frame?: string;
  analysis?: Record<string, unknown> | null;
  timestamp: string;
}

export interface WsAlertMessage {
  type: "alert";
  timestamp: string;
  alert: Alert;
}

export interface LiveSessionState {
  is_live: boolean;
  primary_source_id: string | null;
  conversation_is_live: boolean;
  started_at: string | null;
}
