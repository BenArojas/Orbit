import { sidecarRequest, sidecarStream } from "@/lib/sidecarClient";
import { requestErrorMessage } from "../utils/requestErrorMessage";
import type { CandleData, RSLeadersResponse, WatchlistInfo } from "@/modules/parallax/api";

import type { ChartSessionOverlays } from "@/types/chartPlanOverlay";
import type { ChartStreamEvent, LiveChartTimeframe } from "@/types/chartStream";
import type { ChartTimeframe } from "@/types/chartTimeframe";
import type { MicrostructureSnapshot } from "@/types/microstructure";
import type { ComparisonSnapshot } from "@/types/strengthCompare";
import type { ChartIndicatorId } from "./chartIndicators";

export const playbookNames = { lpb: "Leader pullback", bo: "Breakout", bor: "Breakout and retest", ath: "All-time-high retest", orb: "Opening high breakout" };
export type PlaybookId = keyof typeof playbookNames;
export type Posture = "healthy" | "selective" | "defensive";
export type Playbooks = Record<PlaybookId, { postures: Posture[]; [key: string]: number | Posture[] }>;
export interface Candidate { conid: number; symbol: string; name: string | null; lists: string[]; leader: boolean }
export interface CandidatePool { items: Candidate[]; watchlists: WatchlistInfo[]; rs: RSLeadersResponse }
export interface Rule { rule: string; value: unknown; required: unknown; pass: boolean | null; coverage: string }
export interface PlaybookPreset {
  id: string;
  name: string;
  description: string;
  settings: Playbooks;
  created_at: string;
  updated_at: string;
}
export interface Analysis {
  conid: number; source: string; coverage: { daily: number; weekly: number; rs: string; ath: string };
  indicators: Record<string, { value: number | null; needs_bars: number; has_bars: number }>;
  playbooks: {
    id: PlaybookId;
    match: boolean | null;
    rules: Rule[];
    near_miss?: boolean;
    failed_rules?: string[];
    proximity_pct?: number | null;
    missing_summary?: string | null;
  }[];
}
export interface ChartEvidence {
  chart_ref?: string;
  source: string; timeframe: ChartTimeframe; candles: CandleData[];
  series: Record<ChartIndicatorId, { points: { time: number; value: number }[]; needs_bars: number; has_bars: number; unit: string }>;
  indicators: Analysis["indicators"]; overlays?: ChartSessionOverlays;
  coverage: { ath_status: string; reason?: string }; issues: string[];
}
export type Period = "1M" | "3M" | "6M" | "1Y";
export interface Comparison {
  status: string; reason?: string; description?: string;
  periods?: Partial<Record<Period, { status: string; reason?: string; from: string; to: string; stock_return: number;
    benchmark_return: number; point_difference: number; verdict: "leading" | "lagging" | "in_line";
    returns: { date: string; stock: number; benchmark: number }[] }>>;
  rs_line?: { date: string; ratio: number; sma_50: number | null }[];
  flag?: string;
}
export interface CompareEvidence {
  source: string; sector_symbol: string | null; sector_source: string | null;
  market: Comparison; sector: Comparison; peers: (Comparison & { conid: number })[];
}
export const ideasChartKey = (conid: number, timeframe: ChartTimeframe, includeExtended = false) =>
  ["ideas", "chart", conid, timeframe, includeExtended ? "ext" : "rth"] as const;

export interface BatchAnalysisResponse {
  items: Record<string, Analysis>;
  errors: Record<string, string>;
}

export const ideasApi = {
  candidates: () => sidecarRequest<CandidatePool>("GET", "/engine/candidates"),
  analysis: (conid: number) => sidecarRequest<Analysis>("GET", `/engine/analysis/${conid}`),
  analysisBatch: (conids: number[]) => sidecarRequest<BatchAnalysisResponse>("POST", "/engine/analysis/batch", { conids }),
  playbooks: () => sidecarRequest<Playbooks>("GET", "/engine/playbooks"),
  savePlaybooks: (settings: Playbooks) => sidecarRequest<Playbooks>("PUT", "/engine/playbooks", settings),
  playbookPresets: () => sidecarRequest<PlaybookPreset[]>("GET", "/engine/playbooks/presets"),
  createPlaybookPreset: (payload: { name: string; description: string; settings: Playbooks }) =>
    sidecarRequest<PlaybookPreset>("POST", "/engine/playbooks/presets", payload),
  activatePlaybookPreset: (presetId: string) =>
    sidecarRequest<Playbooks>("POST", `/engine/playbooks/presets/${presetId}/activate`),
  deletePlaybookPreset: (presetId: string) =>
    sidecarRequest<void>("DELETE", `/engine/playbooks/presets/${presetId}`),
  chart: (conid: number, timeframe: ChartTimeframe, signal?: AbortSignal, includeExtended = false) =>
    sidecarRequest<ChartEvidence>(
      "GET",
      `/engine/chart/${conid}?timeframe=${timeframe}&include_extended=${includeExtended ? "true" : "false"}`,
      undefined,
      signal,
    ),
  microstructure: (conid: number, signal?: AbortSignal) =>
    sidecarRequest<MicrostructureSnapshot>("GET", `/engine/microstructure/${conid}`, undefined, signal),
  chartStream: (conid: number, timeframe: LiveChartTimeframe, signal: AbortSignal) =>
    sidecarStream<ChartStreamEvent>(`/engine/chart/${conid}/stream?timeframe=${timeframe}`, signal),
  comparisonSnapshot: (conid: number, timeframe: ChartTimeframe, signal?: AbortSignal) =>
    sidecarRequest<ComparisonSnapshot>("GET", `/engine/compare/${conid}/snapshot?timeframe=${timeframe}`, undefined, signal),
  compare: (conid: number, peers: number[]) => sidecarRequest<CompareEvidence>("GET", `/engine/compare/${conid}?${new URLSearchParams(peers.map((id) => ["peers", String(id)]))}`),
  importList: (name: string, tickers: string[]) => sidecarRequest<{ id: string }>("POST", "/watchlist/import-tickers", { name, tickers }),
};

export const analysisKey = ["ideas", "analysis"] as const;
export function errorText(error: unknown) { return requestErrorMessage(error, "Data unavailable. Check the connection and retry."); }
export function valueText(value: unknown): string {
  if (value == null) return "Unavailable";
  if (typeof value === "number") return Number.isInteger(value) ? String(value) : value.toFixed(2);
  if (Array.isArray(value)) return value.join(", ") || "Off in every posture";
  return String(value);
}
