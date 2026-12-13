import { isTauri } from "@tauri-apps/api/core";
import { API_BASE } from "@/config/endpoints";
import { sessionProtocols } from "@/lib/sidecarSession";
import type {
  DepthLevel,
  DepthStatus,
  DepthWireEvent,
  LiquidityFrame,
  MarketDataEntitlement,
  QuoteWireEvent,
} from "@/types/microstructure";

const ENTITLEMENTS = new Set<MarketDataEntitlement>([
  "unknown", "live", "frozen", "delayed", "delayed_frozen", "partial", "unavailable",
]);
const DEPTH_STATUSES = new Set<DepthStatus>(["waiting", "ready", "reset", "unavailable"]);
const FRESHNESS_VALUES = new Set(["fresh", "stale", "unknown"] as const);

function finiteNumber(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function parseEntitlement(value: unknown): MarketDataEntitlement {
  return typeof value === "string" && ENTITLEMENTS.has(value as MarketDataEntitlement)
    ? (value as MarketDataEntitlement)
    : "unknown";
}

function parseLevels(raw: unknown): DepthLevel[] {
  if (!Array.isArray(raw)) return [];
  const levels: DepthLevel[] = [];
  for (const item of raw) {
    if (!item || typeof item !== "object") continue;
    const row = item as Record<string, unknown>;
    const price = finiteNumber(row.price);
    const size = finiteNumber(row.size);
    if (price === null || size === null || price <= 0 || size <= 0) continue;
    const mm = typeof row.market_maker === "string" && row.market_maker.trim() ? row.market_maker.trim() : null;
    levels.push({ price, size, market_maker: mm });
  }
  return levels;
}

function parseDepthEvent(msg: Record<string, unknown>, conid: number, connectionId: string): DepthWireEvent | null {
  if (msg.conid !== conid) return null;
  const wireCid = typeof msg.connection_id === "string" ? msg.connection_id : null;
  if (wireCid !== connectionId) return null;
  if (!Number.isSafeInteger(msg.sequence) || Number(msg.sequence) <= 0) return null;
  const bids = parseLevels(msg.bids);
  const asks = parseLevels(msg.asks);
  const rawStatus = typeof msg.depth_status === "string" && DEPTH_STATUSES.has(msg.depth_status as DepthStatus)
    ? (msg.depth_status as DepthStatus)
    : msg.unavailable_reason ? "unavailable" : bids.length || asks.length ? "ready" : "waiting";
  return {
    type: "tws_depth_update",
    conid,
    bids,
    asks,
    entitlement: parseEntitlement(msg.entitlement),
    unavailable_reason: typeof msg.unavailable_reason === "string" ? msg.unavailable_reason : null,
    connection_id: wireCid,
    sequence: finiteNumber(msg.sequence) ?? 0,
    observed_at: typeof msg.observed_at === "string" ? msg.observed_at : null,
    depth_status: rawStatus,
    error_code: finiteNumber(msg.error_code),
    is_smart_depth: msg.is_smart_depth === true,
  };
}

function parseQuoteEvent(msg: Record<string, unknown>, conid: number): QuoteWireEvent | null {
  if (msg.conid !== conid) return null;
  const freshness = typeof msg.freshness === "string" && FRESHNESS_VALUES.has(msg.freshness as "fresh" | "stale" | "unknown")
    ? (msg.freshness as "fresh" | "stale" | "unknown")
    : "unknown";
  return {
    type: "tws_quote",
    conid,
    last: finiteNumber(msg.last),
    bid: finiteNumber(msg.bid),
    ask: finiteNumber(msg.ask),
    bid_size: finiteNumber(msg.bid_size),
    ask_size: finiteNumber(msg.ask_size),
    entitlement: parseEntitlement(msg.entitlement),
    unavailable_reason: typeof msg.unavailable_reason === "string" ? msg.unavailable_reason : null,
    received_at: typeof msg.received_at === "string" ? msg.received_at : null,
    age_seconds: finiteNumber(msg.age_seconds),
    freshness,
    entry_data_eligible: msg.entry_data_eligible === true,
  };
}

export function parseLiquidityMessage(raw: string, conid: number, connectionId: string, nowMs: number): LiquidityFrame | null {
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!parsed || typeof parsed !== "object") return null;
  const msg = parsed as Record<string, unknown>;
  if (msg.type === "tws_depth_update") {
    const event = parseDepthEvent(msg, conid, connectionId);
    return event ? { kind: "depth", event, receivedAtMs: nowMs } : null;
  }
  if (msg.type === "tws_quote") {
    const event = parseQuoteEvent(msg, conid);
    return event ? { kind: "quote", event, receivedAtMs: nowMs } : null;
  }
  if (msg.type === "tws_stream_status" && typeof msg.connected === "boolean") {
    return { kind: "status", connected: msg.connected, receivedAtMs: nowMs };
  }
  if (msg.type === "tws_stream_error" && typeof msg.message === "string") {
    return { kind: "error", message: msg.message, receivedAtMs: nowMs };
  }
  return null;
}

export function subscribeLiquidity(
  conid: number,
  connectionId: string,
  receive: (frame: LiquidityFrame) => void,
): () => void {
  let closed = false;
  let ws: WebSocket | null = null;
  let notifiedClose = false;

  const emitClosed = () => {
    if (closed || notifiedClose) return;
    notifiedClose = true;
    receive({ kind: "status", connected: false, receivedAtMs: Date.now() });
  };

  const open = async () => {
    const protocols = isTauri() ? await sessionProtocols().catch(() => []) : [];
    if (closed) return;
    const url = `${API_BASE.replace(/^http/, "ws")}/broker/ws`;
    ws = protocols.length ? new WebSocket(url, protocols) : new WebSocket(url);
    ws.onopen = () => {
      if (closed || !ws) return;
      ws.send(JSON.stringify({ action: "subscribe", channel: "depth", conid }));
      ws.send(JSON.stringify({ action: "subscribe", channel: "quote", conid }));
    };
    ws.onmessage = (event) => {
      if (closed) return;
      const frame = parseLiquidityMessage(String(event.data), conid, connectionId, Date.now());
      if (frame) receive(frame);
    };
    ws.onerror = emitClosed;
    ws.onclose = emitClosed;
  };

  void open().catch(emitClosed);

  return () => {
    closed = true;
    try {
      if (ws?.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ action: "unsubscribe", channel: "depth", conid }));
        ws.send(JSON.stringify({ action: "unsubscribe", channel: "quote", conid }));
      }
      ws?.close();
    } catch { /* socket already closed */ }
  };
}
