import type { ChartStreamBar } from "@/types/chartStream";
import type { StrengthBar, StrengthReading, StrengthSeries, StrengthWindow } from "@/types/strengthCompare";

export function strengthBars(series: StrengthSeries, live: readonly ChartStreamBar[], window: StrengthWindow | null): StrengthBar[] {
  const bars = new Map<number, StrengthBar>(series.candles.map((bar) => [bar.time, { ...bar, complete: true }]));
  for (const { conid, candle, complete } of live) {
    if (conid !== series.conid || !window || candle.time < window.open || candle.time >= window.close) continue;
    if (!bars.get(candle.time)?.complete || complete) bars.set(candle.time, { ...candle, complete });
  }
  return [...bars.values()].sort((a, b) => a.time - b.time);
}

export function compareStrength(stock: readonly StrengthBar[], benchmark: readonly StrengthBar[], window: StrengthWindow | null): StrengthReading | null {
  const byTime = new Map(benchmark.map((bar) => [bar.time, bar]));
  const pairs = stock.flatMap((bar) => {
    const reference = byTime.get(bar.time);
    if (!reference || bar.complete !== reference.complete) return [];
    if (window && (bar.time < window.open || bar.time >= window.close)) return [];
    return [{ bar, reference }];
  });
  const first = pairs[0];
  const latest = pairs[pairs.length - 1];
  if (!first || !latest) return null;
  const anchoredAtOpen = Boolean(window && first.bar.time === window.open);
  if (!anchoredAtOpen && pairs.length < 2) return null;
  const stockStart = anchoredAtOpen ? first.bar.open : first.bar.close;
  const benchmarkStart = anchoredAtOpen ? first.reference.open : first.reference.close;
  if (stockStart <= 0 || benchmarkStart <= 0) return null;
  const stockChange = (latest.bar.close / stockStart - 1) * 100;
  const benchmarkChange = (latest.reference.close / benchmarkStart - 1) * 100;
  return {
    stockChange,
    benchmarkChange,
    gap: stockChange - benchmarkChange,
    start: first.bar.time,
    asOf: latest.bar.time,
    forming: !latest.bar.complete,
    anchoredAtOpen,
  };
}
