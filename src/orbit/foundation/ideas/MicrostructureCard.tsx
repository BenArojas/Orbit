import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import type { DepthView, MicrostructureCardProps } from "@/types/microstructure";
import { useFoundationPreferences } from "../preferences";
import { ideasApi } from "./api";
import { EntryDepth } from "./components/EntryDepth";
import { buildDepthView, nextFeedExpiry } from "./domain/depthView";
import { EMPTY_LIQUIDITY_FEED, useDepthStream, usePageVisible } from "./useDepthStream";
import "./microstructure.css";

function offlineView(connection: MicrostructureCardProps["connection"], entry: MicrostructureCardProps["entry"]): DepthView {
  const waiting = connection === "checking";
  const detail = waiting
    ? "Checking IBKR connection."
    : connection === "disconnected"
      ? "Connect IBKR to view live liquidity and depth."
      : "IBKR liquidity feed is unavailable.";
  return {
    mode: waiting ? "waiting" : "unavailable",
    statusTone: waiting ? "quiet" : "unavailable",
    statusLabel: waiting ? "Connecting…" : "IBKR offline",
    statusDetail: detail,
    announcement: detail,
    depthSourceLabel: null,
    quoteSourceLabel: null,
    quoteDelayed: false,
    bestBid: null,
    bestAsk: null,
    spreadLabel: null,
    entry: entry && Number.isFinite(entry.price) && entry.price > 0 ? entry : null,
    entryDistanceLabel: null,
    entryRelation: { kind: "none" },
    entrySummaryText: null,
    bids: [],
    asks: [],
    bars: [],
    maxVisibleSize: 0,
    lastDepthAtMs: null,
  };
}

export function MicrostructureCard({ conid, symbol, connection, connectionId = null, entry = null }: MicrostructureCardProps) {
  const enabled = useFoundationPreferences((s) => s.showLevel2Card);
  const online = connection === "connected";
  const visible = usePageVisible();
  const effectiveCid = online ? connectionId : null;
  const ready = enabled && visible && online && conid > 0 && !!effectiveCid;
  const feed = useDepthStream(conid, effectiveCid, ready);
  const [, refresh] = useState(0);
  const now = Date.now();
  const expiry = nextFeedExpiry(feed, now);
  useEffect(() => {
    if (!Number.isFinite(expiry)) return;
    const timer = setTimeout(() => refresh(tick => tick + 1), Math.max(0, expiry - Date.now()));
    return () => clearTimeout(timer);
  }, [expiry]);

  const micro = useQuery({
    queryKey: ["ideas", "microstructure", conid, effectiveCid],
    queryFn: ({ signal }) => ideasApi.microstructure(conid, signal),
    enabled: ready,
    staleTime: 60_000,
    refetchInterval: ready ? 300_000 : false,
    refetchOnWindowFocus: false,
    retry: false,
  });

  const view = ready ? buildDepthView(feed, entry, now) : offlineView(connection, entry);
  if (!enabled) return null;
  return <EntryDepth symbol={symbol} view={view} rvol={ready ? micro.data : undefined} />;
}

export { EMPTY_LIQUIDITY_FEED };
