import type { CandleData } from "@/modules/parallax/api";
import type { ChartTimeframe } from "./chartTimeframe";

export type LiveChartTimeframe = Exclude<ChartTimeframe, "1w" | "1m">;
export type ChartFeedState = "connecting" | "updating" | "closed" | "unavailable";

type ChartStreamIdentity = { conid: number; timeframe: LiveChartTimeframe };

export type ChartStreamBar = ChartStreamIdentity & {
  type: "bar";
  complete: boolean;
  candle: CandleData;
};

type ChartStreamStatus = ChartStreamIdentity & {
  type: "status";
  state: "closed" | "unavailable";
  retryAt: number | null;
};

export type ChartStreamEvent = ChartStreamBar | ChartStreamStatus;

export function supportsChartStream(timeframe: ChartTimeframe): timeframe is LiveChartTimeframe {
  return timeframe !== "1w" && timeframe !== "1m";
}
