/**
 * useMonitoring — live-updating monitoring-task list.
 *
 * - Initial load via GET /monitoring/tasks (through useApi).
 * - Subscribes to /ws/monitoring for `task_status` events and patches the
 *   local task list in place (insert / update / remove).
 * - Exposes create/stop/delete helpers so the Monitor screen can drive the
 *   full CRUD flow from one hook.
 */
import { useCallback, useEffect, useRef, useState } from "react";

import * as api from "../lib/api";
import type { MonitoringTask, MonitoringTaskCreate } from "../lib/types";
import { WSClient } from "../lib/websocket";

interface State {
  tasks: MonitoringTask[];
  loading: boolean;
  error: string | null;
  refreshing: boolean;
}

export function useMonitoring() {
  const [state, setState] = useState<State>({
    tasks: [],
    loading: true,
    error: null,
    refreshing: false,
  });
  const wsRef = useRef<WSClient | null>(null);

  // -------------------------------------------------------------------------
  // Fetch
  // -------------------------------------------------------------------------

  const fetchTasks = useCallback(async (background = false) => {
    setState((prev) => ({
      ...prev,
      loading: background ? prev.loading : true,
      refreshing: background,
      error: background ? prev.error : null,
    }));
    try {
      const res = await api.listMonitoringTasks();
      setState((prev) => ({
        ...prev,
        tasks: res.tasks,
        loading: false,
        refreshing: false,
      }));
    } catch (e: unknown) {
      setState((prev) => ({
        ...prev,
        loading: false,
        refreshing: false,
        error: e instanceof Error ? e.message : "Failed to load tasks",
      }));
    }
  }, []);

  useEffect(() => {
    void fetchTasks(false);
  }, [fetchTasks]);

  // -------------------------------------------------------------------------
  // Live updates — /ws/monitoring
  // -------------------------------------------------------------------------

  useEffect(() => {
    const client = new WSClient("monitoring", {
      onMessage: (msg) => {
        if (msg.type !== "task_status") return;
        const incoming = msg.task as Partial<MonitoringTask> | undefined;
        if (!incoming?.id) return;

        setState((prev) => {
          const existingIdx = prev.tasks.findIndex((t) => t.id === incoming.id);

          // Backend-initiated removal: `task.status === "deleted"` is the
          // convention for gone-tasks. `MonitoringTask["status"]` doesn't
          // include "deleted" because it's a pseudo-status only used in the
          // WebSocket payload — cast through unknown to compare safely.
          if ((incoming.status as unknown as string) === "deleted") {
            if (existingIdx < 0) return prev;
            const next = [...prev.tasks];
            next.splice(existingIdx, 1);
            return { ...prev, tasks: next };
          }

          if (existingIdx >= 0) {
            const merged = {
              ...prev.tasks[existingIdx],
              ...(incoming as MonitoringTask),
            };
            const next = [...prev.tasks];
            next[existingIdx] = merged;
            return { ...prev, tasks: next };
          }

          // New task — only accept if we have the full shape.
          if (incoming.raw_command && incoming.scope && incoming.status) {
            return {
              ...prev,
              tasks: [incoming as MonitoringTask, ...prev.tasks],
            };
          }
          // Partial update for an unknown task — refetch authoritative list.
          void fetchTasks(true);
          return prev;
        });
      },
    });
    wsRef.current = client;
    void client.connect();
    return () => {
      client.disconnect();
      wsRef.current = null;
    };
  }, [fetchTasks]);

  // -------------------------------------------------------------------------
  // Actions
  // -------------------------------------------------------------------------

  const createTask = useCallback(
    async (body: MonitoringTaskCreate) => {
      const res = await api.createMonitoringTask(body);
      setState((prev) => {
        // Replace if the task id already surfaced via the WebSocket.
        const idx = prev.tasks.findIndex((t) => t.id === res.task.id);
        if (idx >= 0) {
          const next = [...prev.tasks];
          next[idx] = res.task;
          return { ...prev, tasks: next };
        }
        return { ...prev, tasks: [res.task, ...prev.tasks] };
      });
      return res;
    },
    []
  );

  const stopTask = useCallback(async (id: string) => {
    const updated = await api.stopMonitoringTask(id);
    setState((prev) => {
      const idx = prev.tasks.findIndex((t) => t.id === id);
      if (idx < 0) return prev;
      const next = [...prev.tasks];
      next[idx] = updated;
      return { ...prev, tasks: next };
    });
    return updated;
  }, []);

  const deleteTask = useCallback(async (id: string) => {
    await api.deleteMonitoringTask(id);
    setState((prev) => ({
      ...prev,
      tasks: prev.tasks.filter((t) => t.id !== id),
    }));
  }, []);

  const refetch = useCallback(() => fetchTasks(true), [fetchTasks]);

  return {
    tasks: state.tasks,
    loading: state.loading,
    refreshing: state.refreshing,
    error: state.error,
    createTask,
    stopTask,
    deleteTask,
    refetch,
  };
}
