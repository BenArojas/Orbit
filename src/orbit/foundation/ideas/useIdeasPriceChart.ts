import { useLayoutEffect, useRef, useState, type RefObject } from "react";
import type { ChartStreamBar } from "@/types/chartStream";
import type { ChartEvidence } from "./api";
import type { ChartIndicatorId } from "./chartIndicators";
import type { ChartViewportPreset } from "./chartRange";
import { createPriceChart } from "./ideasPriceChartFactory";
import { useIdeasChartData } from "./useIdeasChartData";

export function useIdeasPriceChart({ host, detachDrawings, data, theme, active, liveBars, preset }: {
  host: RefObject<HTMLDivElement | null>;
  detachDrawings: RefObject<(() => void) | null>;
  data?: ChartEvidence;
  theme: string;
  active: readonly ChartIndicatorId[];
  liveBars: readonly ChartStreamBar[];
  preset: ChartViewportPreset;
}) {
  const [chart, setChart] = useState<ReturnType<typeof createPriceChart> | null>(null);
  const [hoverTime, setHoverTime] = useState<number | null>(null);
  const [visible, setVisible] = useState("");
  const [visibleSeconds, setVisibleSeconds] = useState<number | null>(null);
  const loadedFrame = useRef<{ timeframe: ChartEvidence["timeframe"]; preset: ChartViewportPreset | null }>(null);
  const lastTime = useRef(0);
  const hasCandles = !!data && (data.candles.length > 0 || liveBars.length > 0);

  useLayoutEffect(() => {
    const node = host.current;
    if (!node || !hasCandles) { setChart(null); setVisibleSeconds(null); return; }
    const created = createPriceChart(node);
    loadedFrame.current = null;
    created.api.subscribeCrosshairMove(({ time, point }) => setHoverTime(point && typeof time === "number" ? time : null));
    created.api.timeScale().subscribeVisibleLogicalRangeChange((range) => {
      if (range) setVisible(`${range.from.toFixed(1)} to ${range.to.toFixed(1)}`);
    });
    created.api.timeScale().subscribeVisibleTimeRangeChange((range) => {
      setVisibleSeconds(typeof range?.from === "number" && typeof range.to === "number" ? range.to - range.from : null);
    });
    const resize = new ResizeObserver(() => created.api.applyOptions({ width: node.clientWidth, height: node.clientHeight }));
    resize.observe(node);
    setChart(created);
    return () => { created.markDisposed(); resize.disconnect(); detachDrawings.current?.(); created.api.remove(); };
  }, [host, detachDrawings, hasCandles]);

  useIdeasChartData({ chart, host, data, theme, active, liveBars, preset, loadedFrame, lastTime, setHoverTime });
  return { chart, visible, hoverTime, visibleSeconds };
}
