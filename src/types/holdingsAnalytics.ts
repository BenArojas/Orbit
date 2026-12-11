import type { LiveHolding } from "@/orbit/foundation/live/api";

export type HoldingSide = "long" | "short" | "flat";
export type HoldingsView = "positions" | "exposure" | "pnl";
export type HoldingPnlPeriod = "today" | "unrealized";

export interface HoldingExposureRow {
  holding: LiveHolding;
  marketValue: number | null;
  grossShare: number | null;
}

export interface HoldingsExposureData {
  rows: HoldingExposureRow[];
  valuedCount: number;
  gross: number | null;
  long: number | null;
  short: number | null;
  net: number | null;
}

export interface HoldingPnlRow {
  holding: LiveHolding;
  value: number | null;
}

export interface HoldingPnlGroups {
  gains: HoldingPnlRow[];
  losses: HoldingPnlRow[];
  flat: HoldingPnlRow[];
  unavailable: HoldingPnlRow[];
  net: number | null;
}
