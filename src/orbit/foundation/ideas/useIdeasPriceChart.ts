import { useLayoutEffect, useRef, useState, type RefObject } from "react";
import { CandlestickSeries, ColorType, CrosshairMode, createChart, HistogramSeries, LineSeries, type IChartApi, type ISeriesApi, type UTCTimestamp } from "lightweight-charts";
import { isIntradayTimeframe } from "@/types/chartTimeframe";
import type { ChartStreamBar } from "@/types/chartStream";
import type { ChartEvidence } from "./api";
import { chartIndicatorIds, indicators, type ChartIndicatorId } from "./chartIndicators";

function addIndicatorLines(api: IChartApi) {
  return Object.fromEntries(chartIndicatorIds.map((key) => [key, api.addSeries(LineSeries, {
    color: indicators[key].color, lineWidth: 2, visible: false,
    lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false,
  })])) as Record<ChartIndicatorId, ISeriesApi<"Line">>;
}

function createPriceChart(node: HTMLDivElement) {
  const api = createChart(node, { width: node.clientWidth, height: node.clientHeight,
    crosshair: { mode: CrosshairMode.Normal },
    layout: { fontFamily: "Geist Mono Variable, monospace", attributionLogo: false },
    grid: { vertLines: { visible: false } },
    rightPriceScale: { minimumWidth: 70, borderVisible: false },
    timeScale: { borderVisible: false, rightOffset: 5, lockVisibleTimeRangeOnResize: true },
    handleScale: { mouseWheel: true, pinch: true, axisPressedMouseMove: true },
    handleScroll: { pressedMouseMove: true, mouseWheel: true, horzTouchDrag: true, vertTouchDrag: false },
  });
  const candles = api.addSeries(CandlestickSeries, { borderVisible: false, priceLineVisible: false });
  const volume = api.addSeries(HistogramSeries, { priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false }, 1);
  api.panes()[1]?.setHeight(80);
  return { api, candles, volume, lines: addIndicatorLines(api) };
}

function styleChart(chart: ReturnType<typeof createPriceChart>, node: HTMLDivElement, theme: string) {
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

function replaceChartData(chart: ReturnType<typeof createPriceChart>, data: ChartEvidence, fit: boolean) {
  const timeScale = chart.api.timeScale();
  const range = fit ? null : timeScale.getVisibleLogicalRange();
  timeScale.applyOptions({ timeVisible: isIntradayTimeframe(data.timeframe) });
  chart.candles.setData(data.candles.map((bar) => ({ ...bar, time: bar.time as UTCTimestamp })));
  chart.volume.setData(data.candles.map((bar) => ({ time: bar.time as UTCTimestamp, value: bar.volume })));
  for (const key of chartIndicatorIds) {
    chart.lines[key].setData((data.series[key]?.points ?? []).map((point) => ({ ...point, time: point.time as UTCTimestamp })));
  }
  if (range) timeScale.setVisibleLogicalRange(range);
  else timeScale.fitContent();
}

function applyLiveBars(chart: ReturnType<typeof createPriceChart>, data: ChartEvidence,
  bars: readonly ChartStreamBar[], lastTime: number) {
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

export function useIdeasPriceChart({ host, detachDrawings, data, theme, active, liveBars }: {
  host: RefObject<HTMLDivElement | null>;
  detachDrawings: RefObject<(() => void) | null>;
  data?: ChartEvidence;
  theme: string;
  active: readonly ChartIndicatorId[];
  liveBars: readonly ChartStreamBar[];
}) {
  const [chart, setChart] = useState<ReturnType<typeof createPriceChart> | null>(null);
  const [hoverTime, setHoverTime] = useState<number | null>(null);
  const [visible, setVisible] = useState("");
  const loadedFrame = useRef<string | null>(null);
  const lastTime = useRef(0);
  const hasCandles = !!data && (data.candles.length > 0 || liveBars.length > 0);

  useLayoutEffect(() => {
    const node = host.current;
    if (!node || !hasCandles) { setChart(null); return; }
    const created = createPriceChart(node);
    loadedFrame.current = null;
    created.api.subscribeCrosshairMove(({ time, point }) => setHoverTime(point && typeof time === "number" ? time : null));
    created.api.timeScale().subscribeVisibleLogicalRangeChange((range) => {
      if (range) setVisible(`${range.from.toFixed(1)} to ${range.to.toFixed(1)}`);
    });
    const resize = new ResizeObserver(() => created.api.applyOptions({ width: node.clientWidth, height: node.clientHeight }));
    resize.observe(node);
    setChart(created);
    return () => { resize.disconnect(); detachDrawings.current?.(); created.api.remove(); };
  }, [host, detachDrawings, hasCandles]);

  useLayoutEffect(() => {
    if (chart && host.current) styleChart(chart, host.current, theme);
  }, [chart, host, theme]);

  useLayoutEffect(() => {
    if (!chart || !data) return;
    setHoverTime(null);
    replaceChartData(chart, data, loadedFrame.current !== data.timeframe);
    loadedFrame.current = data.timeframe;
    lastTime.current = 0;
  }, [chart, data]);

  useLayoutEffect(() => {
    if (chart && data) lastTime.current = applyLiveBars(chart, data, liveBars, lastTime.current);
  }, [chart, data, liveBars]);

  useLayoutEffect(() => {
    for (const key of chartIndicatorIds) chart?.lines[key].applyOptions({ visible: active.includes(key) });
  }, [chart, active]);
  return { chart, visible, hoverTime };
}
