import { useLayoutEffect, type RefObject } from "react";
import { ColorType, type UTCTimestamp } from "lightweight-charts";
import { isIntradayTimeframe } from "@/types/chartTimeframe";
import type { ChartStreamBar } from "@/types/chartStream";
import type { ChartEvidence } from "./api";
import { chartIndicatorIds, type ChartIndicatorId } from "./chartIndicators";
import { chartLogicalRange, defaultChartRange, type ChartViewportPreset } from "./chartRange";
import type { createPriceChart } from "./ideasPriceChartFactory";

type Chart = ReturnType<typeof createPriceChart>;
type LoadedFrame = { timeframe: ChartEvidence["timeframe"]; preset: ChartViewportPreset | null };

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

function replaceChartData(chart: Chart, data: ChartEvidence, preset: ChartViewportPreset, loaded: LoadedFrame | null) {
  const timeScale = chart.api.timeScale();
  const matching = data.timeframe === preset.timeframe;
  const reset = !loaded || loaded.timeframe !== data.timeframe || (matching && loaded.preset !== preset);
  const range = reset ? chartLogicalRange(matching ? preset.range : defaultChartRange(data.timeframe), data.timeframe, data.candles)
    : timeScale.getVisibleLogicalRange();
  timeScale.applyOptions({ timeVisible: isIntradayTimeframe(data.timeframe) });
  chart.candles.setData(data.candles.map((bar) => ({ ...bar, time: bar.time as UTCTimestamp })));
  chart.volume.setData(data.candles.map((bar) => ({ time: bar.time as UTCTimestamp, value: bar.volume })));
  for (const key of chartIndicatorIds) {
    chart.lines[key].setData((data.series[key]?.points ?? []).map((point) => ({ ...point, time: point.time as UTCTimestamp })));
  }
  if (range) timeScale.setVisibleLogicalRange(range);
  else timeScale.fitContent();
  return { timeframe: data.timeframe, preset: matching ? preset : null };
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
    setHoverTime(null);
    loadedFrame.current = replaceChartData(chart, data, preset, loadedFrame.current);
    lastTime.current = 0;
  }, [chart, data, preset, loadedFrame, lastTime, setHoverTime]);
  useLayoutEffect(() => {
    if (chart && data) lastTime.current = applyLiveBars(chart, data, liveBars, lastTime.current);
  }, [chart, data, liveBars, lastTime]);
  useLayoutEffect(() => {
    for (const key of chartIndicatorIds) chart?.lines[key].applyOptions({ visible: active.includes(key) });
  }, [chart, active]);
}
