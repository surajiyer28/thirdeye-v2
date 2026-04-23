/**
 * useAlerts — live-updating alert inbox.
 *
 * - Initial load via GET /alerts (+ /alerts/unread-count).
 * - Subscribes to /ws/alerts; every incoming `{type:"alert", alert}` is
 *   prepended (or merged if it already exists) and the unread counter is
 *   incremented.
 * - Exposes acknowledge / dismiss / clear-all helpers.
 */
import { useCallback, useEffect, useRef, useState } from "react";

import * as api from "../lib/api";
import type { Alert } from "../lib/types";
import { WSClient } from "../lib/websocket";

interface State {
  alerts: Alert[];
  unread: number;
  loading: boolean;
  refreshing: boolean;
  error: string | null;
}

export interface UseAlertsOptions {
  severity?: string;
  limit?: number;
}

export function useAlerts(options: UseAlertsOptions = {}) {
  const { severity, limit } = options;
  const [state, setState] = useState<State>({
    alerts: [],
    unread: 0,
    loading: true,
    refreshing: false,
    error: null,
  });
  const wsRef = useRef<WSClient | null>(null);

  // -------------------------------------------------------------------------
  // Fetch
  // -------------------------------------------------------------------------

  const fetchAlerts = useCallback(
    async (background: boolean) => {
      setState((prev) => ({
        ...prev,
        loading: background ? prev.loading : true,
        refreshing: background,
        error: background ? prev.error : null,
      }));
      try {
        const [list, unreadRes] = await Promise.all([
          api.listAlerts({ severity, limit }),
          api.getUnreadAlertCount().catch(() => ({ unread: 0 })),
        ]);
        setState((prev) => ({
          ...prev,
          alerts: list.alerts,
          unread: unreadRes.unread ?? 0,
          loading: false,
          refreshing: false,
        }));
      } catch (e: unknown) {
        setState((prev) => ({
          ...prev,
          loading: false,
          refreshing: false,
          error: e instanceof Error ? e.message : "Failed to load alerts",
        }));
      }
    },
    [severity, limit]
  );

  useEffect(() => {
    void fetchAlerts(false);
  }, [fetchAlerts]);

  // -------------------------------------------------------------------------
  // Live updates — /ws/alerts
  // -------------------------------------------------------------------------

  useEffect(() => {
    const client = new WSClient("alerts", {
      onMessage: (msg) => {
        if (msg.type !== "alert") return;
        const incoming = msg.alert as Alert | undefined;
        if (!incoming?.id) return;
        setState((prev) => {
          const idx = prev.alerts.findIndex((a) => a.id === incoming.id);
          if (idx >= 0) {
            const next = [...prev.alerts];
            next[idx] = { ...prev.alerts[idx], ...incoming };
            return { ...prev, alerts: next };
          }
          return {
            ...prev,
            alerts: [incoming, ...prev.alerts],
            unread: incoming.is_read ? prev.unread : prev.unread + 1,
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

  const acknowledge = useCallback(async (id: string) => {
    const updated = await api.acknowledgeAlert(id);
    setState((prev) => {
      const idx = prev.alerts.findIndex((a) => a.id === id);
      if (idx < 0) return prev;
      const wasUnread = !prev.alerts[idx].is_read;
      const next = [...prev.alerts];
      next[idx] = updated;
      return {
        ...prev,
        alerts: next,
        unread: wasUnread ? Math.max(0, prev.unread - 1) : prev.unread,
      };
    });
  }, []);

  const dismiss = useCallback(async (id: string) => {
    await api.dismissAlert(id);
    setState((prev) => {
      const target = prev.alerts.find((a) => a.id === id);
      const wasUnread = target ? !target.is_read : false;
      return {
        ...prev,
        alerts: prev.alerts.filter((a) => a.id !== id),
        unread: wasUnread ? Math.max(0, prev.unread - 1) : prev.unread,
      };
    });
  }, []);

  const clearAll = useCallback(async () => {
    await api.clearAllAlerts();
    setState((prev) => ({ ...prev, alerts: [], unread: 0 }));
  }, []);

  const refetch = useCallback(() => fetchAlerts(true), [fetchAlerts]);

  return {
    alerts: state.alerts,
    unread: state.unread,
    loading: state.loading,
    refreshing: state.refreshing,
    error: state.error,
    acknowledge,
    dismiss,
    clearAll,
    refetch,
  };
}
