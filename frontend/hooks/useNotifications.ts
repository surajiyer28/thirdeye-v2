/**
 * useNotifications — live-updating proactive notification feed.
 *
 * Mirrors useAlerts but for the `notifications` table. Subscribes to
 * `/ws/alerts` (the same channel alerts use — WS connections are cheap
 * and the backend reuses this channel with a distinct `type` field) and
 * filters incoming frames for `{type: "notification"}`.
 *
 * Initial load via GET /notifications.  Exposes dismiss for the standard
 * CRUD pattern; unread count is derived client-side since there is no
 * dedicated /notifications/unread-count endpoint.
 */
import { useCallback, useEffect, useRef, useState } from "react";

import * as api from "../lib/api";
import type { NotificationItem } from "../lib/types";
import { WSClient } from "../lib/websocket";

interface State {
  notifications: NotificationItem[];
  loading: boolean;
  refreshing: boolean;
  error: string | null;
}

export function useNotifications() {
  const [state, setState] = useState<State>({
    notifications: [],
    loading: true,
    refreshing: false,
    error: null,
  });
  const wsRef = useRef<WSClient | null>(null);

  // -------------------------------------------------------------------------
  // Fetch
  // -------------------------------------------------------------------------

  const fetchNotifications = useCallback(async (background: boolean) => {
    setState((prev) => ({
      ...prev,
      loading: background ? prev.loading : true,
      refreshing: background,
      error: background ? prev.error : null,
    }));
    try {
      const list = await api.listNotifications();
      setState((prev) => ({
        ...prev,
        notifications: list.notifications,
        loading: false,
        refreshing: false,
      }));
    } catch (e: unknown) {
      setState((prev) => ({
        ...prev,
        loading: false,
        refreshing: false,
        error: e instanceof Error ? e.message : "Failed to load notifications",
      }));
    }
  }, []);

  useEffect(() => {
    void fetchNotifications(false);
  }, [fetchNotifications]);

  // -------------------------------------------------------------------------
  // Live updates — /ws/alerts, filtered by msg.type === "notification"
  // -------------------------------------------------------------------------

  useEffect(() => {
    const client = new WSClient("alerts", {
      onMessage: (msg) => {
        if (msg.type !== "notification") return;
        const incoming = msg.notification as NotificationItem | undefined;
        if (!incoming?.id) return;
        setState((prev) => {
          const idx = prev.notifications.findIndex((n) => n.id === incoming.id);
          if (idx >= 0) {
            const next = [...prev.notifications];
            next[idx] = { ...prev.notifications[idx], ...incoming };
            return { ...prev, notifications: next };
          }
          return {
            ...prev,
            notifications: [incoming, ...prev.notifications],
          };
        });
      },
    });
    wsRef.current = client;
    void client.connect();
    return () => {
      client.disconnect();
      wsRef.current = null;
    };
  }, []);

  // -------------------------------------------------------------------------
  // Actions
  // -------------------------------------------------------------------------

  const dismiss = useCallback(async (id: string) => {
    await api.dismissNotification(id);
    setState((prev) => ({
      ...prev,
      notifications: prev.notifications.map((n) =>
        n.id === id ? { ...n, is_read: true } : n
      ),
    }));
  }, []);

  const refetch = useCallback(
    () => fetchNotifications(true),
    [fetchNotifications]
  );

  const unread = state.notifications.filter((n) => !n.is_read).length;

  return {
    notifications: state.notifications,
    unread,
    loading: state.loading,
    refreshing: state.refreshing,
    error: state.error,
    dismiss,
    refetch,
  };
}
