import { useEffect, useRef, useState } from "react";
import { subscribeLiquidity } from "@/services/depthStream";
import type { DepthWireEvent, LiquidityFeed, LiquidityFrame } from "@/types/microstructure";

const TERMINAL_DEPTH_CODES = new Set([200, 309, 321, 322, 354, 2152, 10089, 10090, 10092, 10197]);
const RECONNECT_DELAYS_MS = [1_000, 2_000, 4_000] as const;
const SLEEP_GAP_MS = 10_000;

export const EMPTY_LIQUIDITY_FEED: LiquidityFeed = {
  connectionId: null,
  socketStatus: "idle",
  depth: null,
  depthObservedAtMs: null,
  depthReceivedAtMs: null,
  quote: null,
  quoteReceivedAtMs: null,
  lastError: null,
};

function isTerminalDenial(event: DepthWireEvent): boolean {
  if (event.depth_status !== "unavailable") return false;
  if (event.error_code !== null && TERMINAL_DEPTH_CODES.has(event.error_code)) return true;
  return event.unavailable_reason !== null;
}

function parseIsoMs(iso: string | null): number | null {
  if (!iso) return null;
  const parsed = Date.parse(iso);
  return Number.isFinite(parsed) ? parsed : null;
}

function applyDepthFrame(prev: LiquidityFeed, ev: DepthWireEvent, receivedAtMs: number, connectionId: string): LiquidityFeed {
  if (ev.connection_id !== connectionId) return prev;
  if (prev.depth && ev.sequence > 0 && prev.depth.sequence > 0 && ev.sequence <= prev.depth.sequence) return prev;
  const denied = isTerminalDenial(ev);
  const hasObservation = ev.depth_status === "ready" && (ev.bids.length > 0 || ev.asks.length > 0);
  const reset = ev.depth_status === "reset";
  return {
    ...prev,
    connectionId,
    socketStatus: denied ? "denied" : "open",
    depth: ev,
    depthObservedAtMs: hasObservation ? parseIsoMs(ev.observed_at) : (reset ? null : prev.depthObservedAtMs),
    depthReceivedAtMs: hasObservation ? receivedAtMs : (reset ? null : prev.depthReceivedAtMs),
    lastError: ev.unavailable_reason,
  };
}

function applyFrame(prev: LiquidityFeed, frame: LiquidityFrame, connectionId: string): LiquidityFeed {
  if (frame.kind === "depth") return applyDepthFrame(prev, frame.event, frame.receivedAtMs, connectionId);
  if (frame.kind === "quote") {
    const hasPrice = frame.event.bid !== null || frame.event.ask !== null || frame.event.last !== null;
    return { ...prev, quote: frame.event, quoteReceivedAtMs: hasPrice ? frame.receivedAtMs : prev.quoteReceivedAtMs };
  }
  if (frame.kind === "status") {
    if (!frame.connected) {
      const denied = prev.socketStatus === "denied";
      return {
        ...prev,
        socketStatus: denied ? "denied" : "closed",
        depth: denied ? prev.depth : null,
        depthObservedAtMs: null,
        depthReceivedAtMs: null,
        quote: null,
        quoteReceivedAtMs: null,
      };
    }
    return { ...prev, socketStatus: prev.socketStatus === "denied" ? "denied" : "open" };
  }
  return { ...prev, lastError: frame.message };
}

export function usePageVisible(): boolean {
  const [visible, setVisible] = useState(() => (typeof document === "undefined" ? true : document.visibilityState === "visible"));
  useEffect(() => {
    if (typeof document === "undefined") return;
    const onChange = () => setVisible(document.visibilityState === "visible");
    document.addEventListener("visibilitychange", onChange);
    return () => document.removeEventListener("visibilitychange", onChange);
  }, []);
  return visible;
}

export function useDepthStream(conid: number, connectionId: string | null, enabled: boolean): LiquidityFeed {
  const active = enabled && conid > 0 && !!connectionId;
  const scopeKey = active ? `${connectionId}:${conid}` : "";
  const [state, setState] = useState<{ key: string; feed: LiquidityFeed }>({ key: "", feed: EMPTY_LIQUIDITY_FEED });
  const generationRef = useRef(0);

  useEffect(() => {
    generationRef.current += 1;
    const gen = generationRef.current;
    if (!active || !connectionId) {
      setState({ key: "", feed: EMPTY_LIQUIDITY_FEED });
      return;
    }

    const key = `${connectionId}:${conid}`;
    setState({ key, feed: { ...EMPTY_LIQUIDITY_FEED, connectionId, socketStatus: "connecting" } });
    let retryIndex = 0;
    let denied = false;
    let retryTimer: ReturnType<typeof setTimeout> | undefined;
    let unsubscribe: (() => void) | null = null;
    let lastHeartbeat = Date.now();
    let attempt = 0;

    const sleepCheck = setInterval(() => {
      const now = Date.now();
      if (now - lastHeartbeat > SLEEP_GAP_MS) {
        if (!denied) {
          clearTimeout(retryTimer);
          setState({ key, feed: { ...EMPTY_LIQUIDITY_FEED, connectionId, socketStatus: "connecting" } });
          connect();
        }
      }
      lastHeartbeat = now;
    }, 2_000);

    const connect = () => {
      if (generationRef.current !== gen || denied) return;
      const current = ++attempt;
      unsubscribe?.();
      unsubscribe = subscribeLiquidity(conid, connectionId, (frame) => {
        if (generationRef.current !== gen || current !== attempt) return;
        if (frame.kind === "depth" && isTerminalDenial(frame.event)) denied = true;
        if (frame.kind === "status" && !frame.connected) {
          attempt++;
          unsubscribe?.();
        }
        setState((prev) => ({
          key,
          feed: applyFrame(prev.key === key ? prev.feed : EMPTY_LIQUIDITY_FEED, frame, connectionId),
        }));
        if (frame.kind === "status" && !frame.connected && !denied && retryIndex < RECONNECT_DELAYS_MS.length) {
          const delay = RECONNECT_DELAYS_MS[retryIndex++];
          setState((prev) => ({
            key,
            feed: { ...(prev.key === key ? prev.feed : EMPTY_LIQUIDITY_FEED), connectionId, socketStatus: "reconnecting" },
          }));
          retryTimer = setTimeout(connect, delay);
        }
      });
    };

    connect();
    return () => {
      generationRef.current += 1;
      clearInterval(sleepCheck);
      clearTimeout(retryTimer);
      unsubscribe?.();
    };
  }, [active, conid, connectionId]);

  return active && state.key === scopeKey ? state.feed : EMPTY_LIQUIDITY_FEED;
}
