import type { CandleData } from "@/modules/parallax/api";
import { isIntradayTimeframe, type ChartTimeframe } from "@/types/chartTimeframe";
import { easternMarketDate } from "./marketIndexReading";

const day = 86_400;
const monthCount = { "1m": 1, "3m": 3, "1y": 12 } as const;

export type ChartRange = "1d" | "5d" | "1m" | "3m" | "1y" | "all";
export type ChartViewportPreset = { timeframe: ChartTimeframe; range: ChartRange };

export function defaultChartRange(timeframe: ChartTimeframe): ChartRange {
  if (isIntradayTimeframe(timeframe)) return timeframe === "1min" || timeframe === "5min" ? "1d" : "5d";
  if (timeframe === "1d") return "3m";
  return timeframe === "1w" ? "1y" : "all";
}

export function timeframeForChartRange(range: ChartRange, current: ChartTimeframe): ChartTimeframe {
  if (range === "1d" || range === "5d") return isIntradayTimeframe(current) ? current : range === "1d" ? "5min" : "15min";
  if (range === "all") return current;
  return "1d";
}

export function isSessionOverlayWindow(timeframe: ChartTimeframe, visibleSeconds: number | null) {
  return isIntradayTimeframe(timeframe) && visibleSeconds !== null && visibleSeconds <= 8 * day;
}

function subtractMonths(time: number, months: number): number {
  const cutoff = new Date(time * 1000);
  const originalDay = cutoff.getUTCDate();
  cutoff.setUTCDate(1);
  cutoff.setUTCMonth(cutoff.getUTCMonth() - months);
  const lastDay = new Date(Date.UTC(cutoff.getUTCFullYear(), cutoff.getUTCMonth() + 1, 0)).getUTCDate();
  cutoff.setUTCDate(Math.min(originalDay, lastDay));
  return cutoff.getTime() / 1000;
}

function firstSessionBar(bars: readonly Pick<CandleData, "time">[], sessions: number): number {
  let lastDate = "";
  for (let index = bars.length - 1; index >= 0; index--) {
    const date = easternMarketDate(bars[index].time);
    if (date === lastDate) continue;
    if (sessions === 0) return index + 1;
    sessions--;
    lastDate = date;
  }
  return 0;
}

export function chartLogicalRange(range: ChartRange, timeframe: ChartTimeframe, bars: readonly Pick<CandleData, "time">[]) {
  if (range === "all" || !bars.length) return null;
  const last = bars[bars.length - 1].time;
  let from: number;
  if (range === "1d" || range === "5d") {
    const sessions = range === "1d" ? 1 : 5;
    from = isIntradayTimeframe(timeframe) ? firstSessionBar(bars, sessions) : Math.max(0, bars.length - sessions);
  } else {
    const cutoff = subtractMonths(last, monthCount[range]);
    from = bars.findIndex((bar) => bar.time >= cutoff);
  }
  return from <= 0 ? null : { from: from - .5, to: bars.length + 2 };
}
