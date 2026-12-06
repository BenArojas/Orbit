import { CandlestickSeries, CrosshairMode, createChart, HistogramSeries, LineSeries, type IChartApi, type ISeriesApi } from "lightweight-charts";
import { chartIndicatorIds, indicators, type ChartIndicatorId } from "./chartIndicators";

function addIndicatorLines(api: IChartApi) {
  return Object.fromEntries(chartIndicatorIds.map((key) => [key, api.addSeries(LineSeries, {
    color: indicators[key].color, lineWidth: 2, visible: false,
    lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false,
  })])) as Record<ChartIndicatorId, ISeriesApi<"Line">>;
}

export function createPriceChart(node: HTMLDivElement) {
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
  const state = { disposed: false };
  return { api, candles, volume, lines: addIndicatorLines(api), isDisposed: () => state.disposed, markDisposed: () => { state.disposed = true; } };
}
