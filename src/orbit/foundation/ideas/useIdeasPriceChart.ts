import { useLayoutEffect, useRef, useState, type RefObject } from "react";
import { MismatchDirection } from "lightweight-charts";
import type { ChartStreamBar } from "@/types/chartStream";
import type { ChartEvidence } from "./api";
import type { ChartIndicatorId } from "./chartIndicators";
import type { ChartViewportPreset } from "./chartRange";
import { createPriceChart } from "./ideasPriceChartFactory";
import { useIdeasChartData } from "./useIdeasChartData";

type PriceChart = ReturnType<typeof createPriceChart>;
const EMPTY_VIEWPORT = { visible: "", visibleSeconds: null as number | null };

function readCandleViewport(chart: PriceChart) {
  const range = chart.api.timeScale().getVisibleLogicalRange();
  if (!range) return EMPTY_VIEWPORT;
  const from = chart.candles.dataByIndex(Math.ceil(range.from), MismatchDirection.NearestRight)?.time;
  const to = chart.candles.dataByIndex(Math.floor(range.to), MismatchDirection.NearestLeft)?.time;
  return {
    visible: `${range.from.toFixed(1)} to ${range.to.toFixed(1)}`,
    visibleSeconds: typeof from === "number" && typeof to === "number" && to >= from ? to - from : null,
  };
}

function observeCandleViewport(chart: PriceChart, update: (value: ReturnType<typeof readCandleViewport>) => void) {
  const scale = chart.api.timeScale();
  let frame: number | undefined;
  const schedule = () => {
    if (frame !== undefined) return;
    frame = requestAnimationFrame(() => {
      frame = undefined;
      if (!chart.isDisposed()) update(readCandleViewport(chart));
    });
  };
  scale.subscribeVisibleLogicalRangeChange(schedule);
  chart.candles.subscribeDataChanged(schedule);
  schedule();
  return () => {
    if (frame !== undefined) cancelAnimationFrame(frame);
    chart.candles.unsubscribeDataChanged(schedule);
    scale.unsubscribeVisibleLogicalRangeChange(schedule);
  };
}

export function useIdeasPriceChart({ host, detachDrawings, data, theme, active, liveBars, preset }: {
  host: RefObject<HTMLDivElement | null>;
  detachDrawings: RefObject<(() => void) | null>;
  data?: ChartEvidence;
  theme: string;
  active: readonly ChartIndicatorId[];
  liveBars: readonly ChartStreamBar[];
  preset: ChartViewportPreset;
}) {
  const [chart, setChart] = useState<PriceChart | null>(null);
  const [hoverTime, setHoverTime] = useState<number | null>(null);
  const [viewport, setViewport] = useState(EMPTY_VIEWPORT);
  const loadedFrame = useRef<{ data: ChartEvidence; preset: ChartViewportPreset | null }>(null);
  const lastTime = useRef(0);
  const hasCandles = !!data && (data.candles.length > 0 || liveBars.length > 0);

  useLayoutEffect(() => {
    const node = host.current;
    if (!node || !hasCandles) { setChart(null); setViewport(EMPTY_VIEWPORT); return; }
    const created = createPriceChart(node);
    loadedFrame.current = null;
    created.api.subscribeCrosshairMove(({ time, point }) => setHoverTime(point && typeof time === "number" ? time : null));
    const stopObserving = observeCandleViewport(created, (next) => {
      setViewport((previous) => previous.visible === next.visible && previous.visibleSeconds === next.visibleSeconds ? previous : next);
    });
    const resize = new ResizeObserver(() => created.api.applyOptions({ width: node.clientWidth, height: node.clientHeight }));
    resize.observe(node);
    setChart(created);
    return () => { created.markDisposed(); stopObserving(); resize.disconnect(); detachDrawings.current?.(); created.api.remove(); };
  }, [host, detachDrawings, hasCandles]);

  useIdeasChartData({ chart, host, data, theme, active, liveBars, preset, loadedFrame, lastTime, setHoverTime });
  return { chart, ...viewport, hoverTime };
}
