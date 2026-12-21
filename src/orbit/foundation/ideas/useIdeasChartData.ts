import { chartTimeLabels } from "./chartTimeLabels";
import { useLayoutEffect, type RefObject } from "react";
import { ColorType, type UTCTimestamp } from "lightweight-charts";
import { isIntradayTimeframe } from "@/types/chartTimeframe";
import type { ChartStreamBar } from "@/types/chartStream";
import type { ChartEvidence } from "./api";
import { chartIndicatorIds, type ChartIndicatorId } from "./chartIndicators";
import { chartLogicalRange, defaultChartRange, type ChartViewportPreset } from "./chartRange";
import type { createPriceChart } from "./ideasPriceChartFactory";

type Chart = ReturnType<typeof createPriceChart>;
type LoadedFrame = { data: ChartEvidence; preset: ChartViewportPreset | null };

function styleChart(chart: Chart, node: HTMLDivElement, theme: string) {
  const css = getComputedStyle(node);
  const color = (name: string) => css.getPropertyValue(name).trim();
  chart.api.applyOptions({
    layout: { background: { type: ColorType.Solid, color: color("--card") }, textColor: color("--ink2") },
    grid: { horzLines: { color: color("--edge") } },
  });
  chart.candles.applyOptions({
    upColor: color("--up"), downColor: color("--down"), wickUpColor: color("--up"), wickDownColor: color("--down"),
  });
  chart.volume.applyOptions({ color: theme === "light" ? "#2459C455" : "#4B83F255" });
}

function replaceChartData(chart: Chart, data: ChartEvidence) {
  chart.candles.setData(data.candles.map((bar) => ({ ...bar, time: bar.time as UTCTimestamp })));
  chart.volume.setData(data.candles.map((bar) => ({ time: bar.time as UTCTimestamp, value: bar.volume })));
  const candleTimes = new Set(data.candles.map(({ time }) => time));
  for (const key of chartIndicatorIds) {
    chart.lines[key].setData((data.series[key]?.points ?? [])
      .filter(({ time }) => candleTimes.has(time)).map((point) => ({ ...point, time: point.time as UTCTimestamp })));
  }
}

function syncChartFrame(chart: Chart, data: ChartEvidence, preset: ChartViewportPreset, loaded: LoadedFrame | null) {
  const timeScale = chart.api.timeScale();
  const matching = data.timeframe === preset.timeframe;
  const frameChanged = loaded?.data.timeframe !== data.timeframe;
  const changed = loaded?.data !== data;
  const reset = frameChanged || (matching && loaded?.preset !== preset);
  if (!changed && !reset) return loaded;
  const previousRange = timeScale.getVisibleLogicalRange();
  if (frameChanged) chart.api.applyOptions(chartTimeLabels(isIntradayTimeframe(data.timeframe)));
  if (changed) replaceChartData(chart, data);
  const candleTimes = changed ? data.candles
    : chart.candles.data().flatMap(({ time }) => typeof time === "number" ? [{ time }] : []);
  const range = reset
    ? chartLogicalRange(matching ? preset.range : defaultChartRange(data.timeframe), data.timeframe, candleTimes)
    : previousRange;
  if (range) timeScale.setVisibleLogicalRange(range);
  else timeScale.fitContent();
  return { data, preset: matching ? preset : loaded?.preset ?? null };
}

function applyLiveBars(chart: Chart, data: ChartEvidence, bars: readonly ChartStreamBar[], lastTime: number) {
  const baseline = data.candles[data.candles.length - 1]?.time ?? 0;
  for (const { candle } of bars) {
    if (candle.time <= baseline || candle.time < lastTime) continue;
    const time = candle.time as UTCTimestamp;
    chart.candles.update({ ...candle, time });
    chart.volume.update({ time, value: candle.volume });
    lastTime = candle.time;
  }
  return lastTime;
}

export function useIdeasChartData({ chart, host, data, theme, active, liveBars, preset, loadedFrame, lastTime, setHoverTime }: {
  chart: Chart | null; host: RefObject<HTMLDivElement | null>; data?: ChartEvidence; theme: string;
  active: readonly ChartIndicatorId[]; liveBars: readonly ChartStreamBar[];
  preset: ChartViewportPreset; loadedFrame: RefObject<LoadedFrame | null>; lastTime: RefObject<number>;
  setHoverTime: (value: number | null) => void;
}) {
  useLayoutEffect(() => {
    if (chart && host.current) styleChart(chart, host.current, theme);
  }, [chart, host, theme]);
  useLayoutEffect(() => {
    if (!chart || !data) return;
    if (loadedFrame.current?.data !== data) {
      setHoverTime(null);
      lastTime.current = 0;
    }
    loadedFrame.current = syncChartFrame(chart, data, preset, loadedFrame.current);
  }, [chart, data, preset, loadedFrame, lastTime, setHoverTime]);
  useLayoutEffect(() => {
    if (chart && data) lastTime.current = applyLiveBars(chart, data, liveBars, lastTime.current);
  }, [chart, data, liveBars, lastTime]);
  useLayoutEffect(() => {
    for (const key of chartIndicatorIds) chart?.lines[key].applyOptions({ visible: active.includes(key) });
  }, [chart, active]);
}
