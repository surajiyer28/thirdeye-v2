/**
 * WebSocket client for Third Eye V2.
 *
 * Adapted from `ThirdEye/frontend/src/services/websocket.ts`. The reconnect
 * loop (max attempts + fixed delay) is kept verbatim.
 *
 * Differences from the source:
 *   - Token comes from AsyncStorage (via `api.wsUrl`), NOT localStorage.
 *   - Per-connection class instead of a global singleton, so each hook owns
 *     its own lifecycle (easier teardown in React Native).
 *   - User scoping is free — the backend's WebSocket endpoints authenticate
 *     via `?token=<JWT>` and broadcast only to connections whose `user_id`
 *     matches the channel's user (see backend/shared/websocket_manager.py).
 */
import * as api from "./api";

export type WSChannel =
  | "live"
  | "feed"
  | "alerts"
  | "monitoring"
  | "system"
  | "capture";

export type WSMessage = Record<string, unknown> & { type?: string };

export interface WSClientCallbacks {
  onMessage?: (msg: WSMessage) => void;
  onOpen?: () => void;
  onClose?: (ev: CloseEvent) => void;
  onError?: (ev: Event) => void;
}

export interface WSClientOptions {
  maxReconnectAttempts?: number;
  reconnectDelayMs?: number;
  /**
   * When true the client will NOT attempt to reconnect after a disconnect.
   * Useful for one-shot connections (e.g. clean shutdown).
   */
  disableReconnect?: boolean;
}

export class WSClient {
  private readonly channel: WSChannel;
  private readonly cb: WSClientCallbacks;
  private readonly maxReconnectAttempts: number;
  private readonly reconnectDelayMs: number;

  private socket: WebSocket | null = null;
  private reconnectAttempts = 0;
  private shouldReconnect = true;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private connecting = false;

  constructor(
    channel: WSChannel,
    callbacks: WSClientCallbacks = {},
    options: WSClientOptions = {}
  ) {
    this.channel = channel;
    this.cb = callbacks;
    this.maxReconnectAttempts = options.maxReconnectAttempts ?? 5;
    this.reconnectDelayMs = options.reconnectDelayMs ?? 3000;
    this.shouldReconnect = !options.disableReconnect;
  }

  // -------------------------------------------------------------------------
  // Lifecycle
  // -------------------------------------------------------------------------

  async connect(): Promise<void> {
    if (this.socket || this.connecting) {
      return;
    }
    this.connecting = true;

    let url: string;
    try {
      url = await api.wsUrl(this.channel);
    } catch (e) {
      this.connecting = false;
      console.error(`[ws/${this.channel}] failed to resolve URL:`, e);
      this.scheduleReconnect();
      return;
    }

    let ws: WebSocket;
    try {
      ws = new WebSocket(url);
    } catch (e) {
      this.connecting = false;
      console.error(`[ws/${this.channel}] failed to construct socket:`, e);
      this.scheduleReconnect();
      return;
    }

    ws.onopen = () => {
      this.connecting = false;
      this.reconnectAttempts = 0;
      console.log(`[ws/${this.channel}] connected`);
      this.cb.onOpen?.();
    };

    ws.onmessage = (event: MessageEvent) => {
      let parsed: WSMessage;
      try {
        parsed = JSON.parse(event.data as string) as WSMessage;
      } catch (e) {
        console.error(`[ws/${this.channel}] invalid JSON:`, e);
        return;
      }
      this.cb.onMessage?.(parsed);
    };

    ws.onerror = (event: Event) => {
      console.error(`[ws/${this.channel}] error`, event);
      this.cb.onError?.(event);
    };

    ws.onclose = (event: CloseEvent) => {
      console.log(`[ws/${this.channel}] closed (code=${event.code})`);
      this.socket = null;
      this.connecting = false;
      this.cb.onClose?.(event);
      if (this.shouldReconnect) {
        this.scheduleReconnect();
      }
    };

    this.socket = ws;
  }

  disconnect(): void {
    this.shouldReconnect = false;
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.socket) {
      try {
        this.socket.close();
      } catch {
        // ignore — socket may already be closed.
      }
      this.socket = null;
    }
  }

  send(data: unknown): void {
    const ws = this.socket;
    if (ws && ws.readyState === WebSocket.OPEN) {
      try {
        ws.send(typeof data === "string" ? data : JSON.stringify(data));
      } catch (e) {
        console.error(`[ws/${this.channel}] send failed:`, e);
      }
    } else {
      // Silently drop when not connected — callers that need guaranteed
      // delivery should listen for onOpen and retry themselves.
      console.warn(`[ws/${this.channel}] send skipped — socket not open`);
    }
  }

  isOpen(): boolean {
    return this.socket?.readyState === WebSocket.OPEN;
  }

  // -------------------------------------------------------------------------
  // Reconnect — verbatim behaviour from ThirdEye: fixed 3s delay, up to 5
  // attempts, counter resets on a successful open.
  // -------------------------------------------------------------------------

  private scheduleReconnect(): void {
    if (!this.shouldReconnect) return;
    if (this.reconnectAttempts >= this.maxReconnectAttempts) {
      console.error(
        `[ws/${this.channel}] max reconnect attempts reached (${this.maxReconnectAttempts})`
      );
      return;
    }
    this.reconnectAttempts += 1;
    const attempt = this.reconnectAttempts;
    console.log(
      `[ws/${this.channel}] reconnect attempt ${attempt}/${this.maxReconnectAttempts} in ${this.reconnectDelayMs}ms`
    );
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      void this.connect();
    }, this.reconnectDelayMs);
  }
}
