import type { StrengthBar } from "@/types/strengthCompare";

export type CompareScaleMode = "relative" | "price";

export interface NormalizedPoint {
  time: number;
  value: number;
}

export interface NormalizedStrengthPair {
  stock: readonly NormalizedPoint[];
  benchmark: readonly NormalizedPoint[];
  baseTime: number | null;
}

function firstSharedBar(
  stock: readonly StrengthBar[],
  benchmark: readonly StrengthBar[],
): { time: number; stockBase: number; benchmarkBase: number } | null {
  const byTime = new Map(benchmark.map((bar) => [bar.time, bar.close]));
  for (const bar of stock) {
    const benchClose = byTime.get(bar.time);
    if (benchClose !== undefined && bar.close > 0 && benchClose > 0) {
      return { time: bar.time, stockBase: bar.close, benchmarkBase: benchClose };
    }
  }
  return null;
}

function pctFrom(bars: readonly StrengthBar[], baseTime: number, baseClose: number): NormalizedPoint[] {
  return bars
    .filter((bar) => bar.time >= baseTime)
    .map((bar) => ({ time: bar.time, value: ((bar.close - baseClose) / baseClose) * 100 }));
}

export function normalizeStrengthSeries(
  stock: readonly StrengthBar[],
  benchmark: readonly StrengthBar[],
  mode: CompareScaleMode,
): NormalizedStrengthPair {
  if (mode === "price") {
    return {
      stock: stock.map((bar) => ({ time: bar.time, value: bar.close })),
      benchmark: benchmark.map((bar) => ({ time: bar.time, value: bar.close })),
      baseTime: stock[0]?.time ?? benchmark[0]?.time ?? null,
    };
  }
  const shared = firstSharedBar(stock, benchmark);
  if (!shared) {
    const s0 = stock[0]?.close;
    const b0 = benchmark[0]?.close;
    return {
      stock: s0 && s0 > 0 ? pctFrom(stock, stock[0].time, s0) : [],
      benchmark: b0 && b0 > 0 ? pctFrom(benchmark, benchmark[0].time, b0) : [],
      baseTime: stock[0]?.time ?? benchmark[0]?.time ?? null,
    };
  }
  return {
    stock: pctFrom(stock, shared.time, shared.stockBase),
    benchmark: pctFrom(benchmark, shared.time, shared.benchmarkBase),
    baseTime: shared.time,
  };
}
