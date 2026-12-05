"use client";

import { useEffect, useState } from "react";
import { WS_BASE } from "@/lib/api";

export interface StreamEvent {
  event_type: string;
  run_id: string;
  stage?: string;
  status?: string;
  message: string;
  progress_percent?: number;
  timestamp?: string;
}

export function usePipelineStream(runId: string | null, enabled = true) {
  const [events, setEvents] = useState<StreamEvent[]>([]);
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    if (!runId || !enabled) return;
    let ws: WebSocket | null = null;
    try {
      ws = new WebSocket(`${WS_BASE}/ws/pipelines/${encodeURIComponent(runId)}`);
      ws.onopen = () => setConnected(true);
      ws.onclose = () => setConnected(false);
      ws.onerror = () => setConnected(false);
      ws.onmessage = (msg) => {
        try {
          const parsed = JSON.parse(msg.data) as StreamEvent;
          setEvents((prev) => [...prev.slice(-150), parsed]);
        } catch {
          // ignore malformed messages
        }
      };
    } catch {
      setConnected(false);
    }

    return () => {
      if (ws && ws.readyState < 2) {
        ws.close();
      }
    };
  }, [runId, enabled]);

  return { events, connected };
}
