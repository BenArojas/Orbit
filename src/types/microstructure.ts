export type DepthStatus = "waiting" | "ready" | "reset" | "unavailable";

export type MarketDataEntitlement =
  | "unknown"
  | "live"
  | "frozen"
  | "delayed"
  | "delayed_frozen"
  | "partial"
  | "unavailable";

export type LiquidityConnectionState = "checking" | "connected" | "disconnected" | "unavailable";

export interface DepthLevel {
  price: number;
  size: number;
  market_maker?: string | null;
}

export interface EntryReference {
  price: number;
  direction: "long" | "short";
}

export interface DepthWireEvent {
  type: "tws_depth_update";
  conid: number;
  bids: DepthLevel[];
  asks: DepthLevel[];
  entitlement: MarketDataEntitlement;
  unavailable_reason: string | null;
  connection_id: string | null;
  sequence: number;
  observed_at: string | null;
  depth_status: DepthStatus;
  error_code: number | null;
  is_smart_depth: boolean;
}

export interface QuoteWireEvent {
  type: "tws_quote";
  conid: number;
  last: number | null;
  bid: number | null;
  ask: number | null;
  bid_size: number | null;
  ask_size: number | null;
  entitlement: MarketDataEntitlement;
  unavailable_reason: string | null;
  received_at: string | null;
  age_seconds: number | null;
  freshness: "fresh" | "stale" | "unknown";
  entry_data_eligible: boolean;
}

export type LiquidityFrame =
  | { kind: "depth"; event: DepthWireEvent; receivedAtMs: number }
  | { kind: "quote"; event: QuoteWireEvent; receivedAtMs: number }
  | { kind: "status"; connected: boolean; receivedAtMs: number }
  | { kind: "error"; message: string; receivedAtMs: number };

export interface LiquidityFeed {
  connectionId: string | null;
  socketStatus: "idle" | "connecting" | "open" | "reconnecting" | "closed" | "denied";
  depth: DepthWireEvent | null;
  depthObservedAtMs: number | null;
  depthReceivedAtMs: number | null;
  quote: QuoteWireEvent | null;
  quoteReceivedAtMs: number | null;
  lastError: string | null;
}

export interface MicrostructureSnapshot {
  conid: number;
  rvol: number | null;
  today_volume: number | null;
  avg_tod_volume: number | null;
  rvol_as_of?: string | null;
  rvol_sessions?: number;
  spread_cents: number | null;
  spread_bps: number | null;
  verdict: "tight" | "normal" | "wide" | "unavailable";
  verdict_label: string;
}

export interface AggregatedDepthBar {
  side: "bid" | "ask";
  price: number;
  priceUnits: number;
  size: number;
  heightPct: number;
  isEntryMatch: boolean;
  venueCount: number;
}

export type EntryBookRelation =
  | { kind: "none" }
  | { kind: "exact"; side: "bid" | "ask"; price: number; displayedSize: number }
  | { kind: "between"; afterIndex: number; label: "No displayed order at this price" }
  | { kind: "outside"; position: "below" | "above"; label: "Outside visible depth" };

export interface DepthView {
  mode: "depth" | "quote_only" | "waiting" | "unavailable";
  statusTone: "live" | "delayed" | "quiet" | "unavailable";
  statusLabel: string;
  statusDetail: string | null;
  announcement: string | null;
  depthSourceLabel: string | null;
  quoteSourceLabel: string | null;
  quoteDelayed: boolean;
  bestBid: number | null;
  bestAsk: number | null;
  spreadLabel: string | null;
  entry: EntryReference | null;
  entryDistanceLabel: string | null;
  entryRelation: EntryBookRelation;
  entrySummaryText: string | null;
  bids: AggregatedDepthBar[];
  asks: AggregatedDepthBar[];
  bars: AggregatedDepthBar[];
  maxVisibleSize: number;
  lastDepthAtMs: number | null;
}

export interface MicrostructureCardProps {
  conid: number;
  symbol: string;
  connection: LiquidityConnectionState;
  connectionId?: string | null;
  entry?: EntryReference | null;
}

export interface EntryDepthProps {
  symbol: string;
  view: DepthView;
  rvol: MicrostructureSnapshot | undefined;
}

export interface UsableQuote {
  bid: number | null;
  ask: number | null;
  bidUnits: number | null;
  askUnits: number | null;
  delayed: boolean;
  sourceLabel: string;
}

export interface CompactBarSelection {
  bars: AggregatedDepthBar[];
  clippedBids: number;
  clippedAsks: number;
  disclosure: string | null;
}
