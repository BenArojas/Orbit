import { useEffect, useState, type RefObject } from "react";
import { CandlestickSeries, ColorType, createChart, HistogramSeries, LineSeries, type IChartApi, type ISeriesApi, type UTCTimestamp } from "lightweight-charts";
import type { ChartEvidence } from "./api";
import { colors, indicators } from "./chartIndicators";

function addIndicatorLines(api: IChartApi, data: ChartEvidence, active: string[]) {
  active.forEach((key) => {
    const points = data.series[key]?.points;
    if (!points?.length) return;
    const index = Object.keys(indicators).indexOf(key);
    const line = api.addSeries(LineSeries, { color: colors[index], lineWidth: 2, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false });
    line.setData(points.map((point) => ({ ...point, time: point.time as UTCTimestamp })));
  });
}

export function useIdeasPriceChart({ host, detachDrawings, data, theme, active, timeframe }: {
  host: RefObject<HTMLDivElement | null>;
  detachDrawings: RefObject<(() => void) | null>;
  data?: ChartEvidence;
  theme: string;
  active: string[];
  timeframe: string;
}) {
  const [chart, setChart] = useState<{ api: IChartApi; candles: ISeriesApi<"Candlestick"> } | null>(null);
  const [visible, setVisible] = useState("");
  useEffect(() => {
    const node = host.current;
    if (!node || !data?.candles.length) { setChart(null); return; }
    const css = getComputedStyle(node);
    const api = createChart(node, { width: node.clientWidth, height: node.clientHeight,
      layout: { background: { type: ColorType.Solid, color: css.getPropertyValue("--card").trim() }, textColor: css.getPropertyValue("--ink2").trim(), fontFamily: "Geist Mono Variable, monospace", attributionLogo: false },
      grid: { vertLines: { visible: false }, horzLines: { color: css.getPropertyValue("--edge").trim() } },
      rightPriceScale: { minimumWidth: 70, borderVisible: false }, timeScale: { timeVisible: timeframe === "5min", borderVisible: false, rightOffset: 5, lockVisibleTimeRangeOnResize: true },
      handleScale: { mouseWheel: true, pinch: true, axisPressedMouseMove: true }, handleScroll: { pressedMouseMove: true, mouseWheel: true, horzTouchDrag: true, vertTouchDrag: false },
    });
    const candles = api.addSeries(CandlestickSeries, { upColor: css.getPropertyValue("--up").trim(), downColor: css.getPropertyValue("--down").trim(), borderVisible: false,
      wickUpColor: css.getPropertyValue("--up").trim(), wickDownColor: css.getPropertyValue("--down").trim(), priceLineVisible: false });
    candles.setData(data.candles.map((bar) => ({ ...bar, time: bar.time as UTCTimestamp })));
    const volume = api.addSeries(HistogramSeries, { priceFormat: { type: "volume" }, color: theme === "light" ? "#2459C455" : "#4B83F255", lastValueVisible: false, priceLineVisible: false }, 1);
    volume.setData(data.candles.map((bar) => ({ time: bar.time as UTCTimestamp, value: bar.volume })));
    api.panes()[1]?.setHeight(80);
    addIndicatorLines(api, data, active);
    api.timeScale().fitContent();
    api.timeScale().subscribeVisibleLogicalRangeChange((range) => { if (range) setVisible(`${range.from.toFixed(1)} to ${range.to.toFixed(1)}`); });
    const resize = new ResizeObserver(() => api.applyOptions({ width: node.clientWidth, height: node.clientHeight }));
    resize.observe(node); setChart({ api, candles });
    return () => { resize.disconnect(); detachDrawings.current?.(); api.remove(); };
  }, [data, theme, active, timeframe]);
  return { chart, visible };
}
