import { useEffect, useState } from "react";
import { isTauri } from "@tauri-apps/api/core";
import { API_BASE } from "@/config/endpoints";
import { sessionProtocols } from "@/lib/sidecarSession";
import type { DepthBookState, DepthLevel } from "@/types/microstructure";

const EMPTY_BOOK: DepthBookState = { bids: [], asks: [], connected: false, status: "idle", updatedAt: null };

function parseDepthFrame(raw: string, conid: number): DepthBookState | null {
  try {
    const msg = JSON.parse(raw) as { type?: string; conid?: number; bids?: DepthLevel[]; asks?: DepthLevel[] };
    if ((msg.type === "tws_depth_update" || msg.type === "depth") && msg.conid === conid) {
      return {
        bids: (msg.bids ?? []).slice(0, 5),
        asks: (msg.asks ?? []).slice(0, 5),
        connected: true,
        status: "open",
        updatedAt: new Date().toISOString(),
      };
    }
  } catch { /* ignore malformed frames */ }
  return null;
}

export function useDepthStream(conid: number, enabled: boolean): DepthBookState {
  const [book, setBook] = useState<DepthBookState>(EMPTY_BOOK);

  useEffect(() => {
    if (!enabled || conid <= 0) {
      setBook(EMPTY_BOOK);
      return;
    }
    setBook({ ...EMPTY_BOOK, status: "connecting" });
    let closed = false;
    let ws: WebSocket | null = null;
    const unavailable = () => {
      if (!closed) setBook((prev) => ({ ...prev, connected: false, status: "unavailable" }));
    };
    const connect = async () => {
      const protocols = isTauri() ? await sessionProtocols().catch(() => []) : [];
      if (closed) return;
      const url = `${API_BASE.replace(/^http/, "ws")}/broker/ws`;
      ws = protocols.length ? new WebSocket(url, protocols) : new WebSocket(url);
      ws.onopen = () => {
        if (closed || !ws) return;
        setBook((prev) => ({ ...prev, connected: true, status: "open" }));
        ws.send(JSON.stringify({ action: "subscribe", channel: "depth", conid }));
      };
      ws.onmessage = (event) => {
        if (closed) return;
        const parsed = parseDepthFrame(String(event.data), conid);
        if (parsed) setBook(parsed);
      };
      ws.onclose = unavailable;
      ws.onerror = unavailable;
    };
    void connect().catch(unavailable);
    return () => {
      closed = true;
      try {
        if (ws?.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({ action: "unsubscribe", channel: "depth", conid }));
        }
        ws?.close();
      } catch { /* ignore */ }
    };
  }, [conid, enabled]);

  return book;
}
