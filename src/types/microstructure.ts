export interface DepthLevel {
  position: number;
  price: number;
  size: number;
  market_maker?: string;
}

export interface DepthBookState {
  bids: DepthLevel[];
  asks: DepthLevel[];
  connected: boolean;
  status: "idle" | "connecting" | "open" | "unavailable";
  updatedAt: string | null;
}

export interface MicrostructureSnapshot {
  conid: number;
  rvol: number | null;
  today_volume: number | null;
  avg_tod_volume: number | null;
  spread_cents: number | null;
  spread_bps: number | null;
  verdict: "tight" | "normal" | "wide" | "unavailable";
  verdict_label: string;
}
