import type { CandleData } from "@/modules/parallax/api";
import type { ChartTimeframe } from "./chartTimeframe";

export type StrengthBenchmark = "market" | "sector";

export interface StrengthSeries {
  conid: number | null;
  symbol: string | null;
  candles: CandleData[];
  issue: string | null;
}

export interface StrengthSession {
  date: string;
  open: number;
  close: number;
  is_open: boolean;
}

export interface ComparisonSnapshot {
  timeframe: ChartTimeframe;
  stock: StrengthSeries;
  market: StrengthSeries;
  sector: StrengthSeries;
  session: StrengthSession | null;
}

export interface StrengthReading {
  stockChange: number;
  benchmarkChange: number;
  gap: number;
  start: number;
  asOf: number;
  forming: boolean;
  anchoredAtOpen: boolean;
}

export interface StrengthWindow {
  open: number;
  close: number;
}

export interface StrengthBar extends CandleData {
  complete: boolean;
}
