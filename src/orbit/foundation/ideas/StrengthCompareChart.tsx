import { useLayoutEffect, useRef } from "react";
import { ColorType, CrosshairMode, createChart, HistogramSeries, LineSeries, type Time, type UTCTimestamp } from "lightweight-charts";
import { isIntradayTimeframe, type ChartTimeframe } from "@/types/chartTimeframe";
import type { StrengthBar } from "@/types/strengthCompare";
import { useSettingsStore } from "@/store/settings";

const clock = new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit", hour12: false, timeZone: "America/New_York" });
const dateLabel = (time: Time) => typeof time === "number" ? new Date(time * 1000).toISOString().slice(0, 10) : String(time);
const timeLabel = (time: Time) => typeof time === "number" ? clock.format(time * 1000) : "";

interface PlotSeries {
  symbol: string;
  bars: readonly StrengthBar[];
}

function createStrengthChart(node: HTMLDivElement) {
  const api = createChart(node, {
    width: node.clientWidth, height: node.clientHeight,
    layout: { attributionLogo: false, fontFamily: "Geist Mono Variable, monospace" },
    crosshair: { mode: CrosshairMode.Normal },
    leftPriceScale: { visible: true, minimumWidth: 55, borderVisible: false },
    rightPriceScale: { visible: true, minimumWidth: 55, borderVisible: false },
    grid: { vertLines: { visible: false } },
    timeScale: { borderVisible: false, fixLeftEdge: true, lockVisibleTimeRangeOnResize: true },
  });
  const common = { lineWidth: 2 as const, priceLineVisible: false };
  const stock = api.addSeries(LineSeries, { ...common, priceScaleId: "left" });
  const benchmark = api.addSeries(LineSeries, { ...common, priceScaleId: "right" });
  const volume = api.addSeries(HistogramSeries, { priceFormat: { type: "volume" }, priceLineVisible: false, lastValueVisible: false }, 1);
  api.panes()[1]?.setHeight(58);
  return { api, stock, benchmark, volume, firstTime: 0, lastTime: 0 };
}

function styleStrengthChart(chart: ReturnType<typeof createStrengthChart>, node: HTMLDivElement) {
  const style = getComputedStyle(node);
  const color = (name: string) => style.getPropertyValue(name).trim();
  chart.api.applyOptions({
    layout: { background: { type: ColorType.Solid, color: color("--card") }, textColor: color("--ink2") },
    grid: { horzLines: { color: color("--edge") } },
  });
  chart.stock.applyOptions({ color: color("--c30") });
  chart.benchmark.applyOptions({ color: color("--warn") });
  chart.volume.applyOptions({ color: `${color("--c30")}55` });
}

function plotStrength(chart: ReturnType<typeof createStrengthChart>, stock: PlotSeries, benchmark: PlotSeries,
  timeframe: ChartTimeframe, fit: boolean) {
  const timeScale = chart.api.timeScale();
  const range = fit ? null : timeScale.getVisibleRange();
  const intraday = isIntradayTimeframe(timeframe);
  chart.api.applyOptions({
    localization: { timeFormatter: intraday ? timeLabel : dateLabel },
    timeScale: { timeVisible: intraday, tickMarkFormatter: intraday ? timeLabel : () => null },
  });
  const toLine = (bar: StrengthBar) => ({ time: bar.time as UTCTimestamp, value: bar.close });
  chart.stock.setData(stock.bars.map(toLine));
  chart.benchmark.setData(benchmark.bars.map(toLine));
  chart.volume.setData(stock.bars.map((bar) => ({ time: bar.time as UTCTimestamp, value: bar.volume })));
  const first = Math.min(stock.bars[0]?.time ?? Infinity, benchmark.bars[0]?.time ?? Infinity);
  const last = Math.max(stock.bars[stock.bars.length - 1]?.time ?? 0, benchmark.bars[benchmark.bars.length - 1]?.time ?? 0);
  if (!range) timeScale.fitContent();
  else if (typeof range.to === "number" && typeof range.from === "number"
    && chart.lastTime && range.to >= chart.lastTime && last > chart.lastTime) {
    const delta = range.from > chart.firstTime ? last - chart.lastTime : 0;
    timeScale.setVisibleRange({ from: (range.from + delta) as UTCTimestamp, to: last as UTCTimestamp });
  } else timeScale.setVisibleRange(range);
  chart.firstTime = first;
  chart.lastTime = last;
}

export function StrengthCompareChart({ stock, benchmark, timeframe, windowKey }: {
  stock: PlotSeries; benchmark: PlotSeries; timeframe: ChartTimeframe; windowKey: string;
}) {
  const host = useRef<HTMLDivElement>(null);
  const chart = useRef<ReturnType<typeof createStrengthChart> | null>(null);
  const plotted = useRef("");
  const theme = useSettingsStore((state) => state.themeMode);

  useLayoutEffect(() => {
    const node = host.current!;
    const created = createStrengthChart(node);
    chart.current = created;
    const resize = new ResizeObserver(() => created.api.resize(node.clientWidth, node.clientHeight));
    resize.observe(node);
    return () => { resize.disconnect(); chart.current = null; created.api.remove(); };
  }, []);
  useLayoutEffect(() => { if (chart.current && host.current) styleStrengthChart(chart.current, host.current); }, [theme]);
  useLayoutEffect(() => {
    if (!chart.current) return;
    const identity = `${stock.symbol}:${timeframe}:${windowKey}`;
    plotStrength(chart.current, stock, benchmark, timeframe, plotted.current !== identity);
    plotted.current = identity;
  }, [stock, benchmark, timeframe, windowKey]);

  return <div ref={host} className="strength-chart" role="img"
    aria-label={`${stock.symbol} and ${benchmark.symbol} price action with ${stock.symbol} volume`} />;
}
