import { useLayoutEffect, useRef, useState, type RefObject } from "react";
import type { ISeriesApi } from "lightweight-charts";
import type { ChartPlanLevelDraft } from "@/types/chartPlanOverlay";
import { buildPlanPriceLines, type PlanPriceLine } from "./chartPlanPriceLines";
import { usePlanLevelDragging } from "./usePlanLevelDragging";

type PlanLevelsOptions = {
  series: ISeriesApi<"Candlestick"> | null;
  containerRef: RefObject<HTMLDivElement | null>;
  plan?: ChartPlanLevelDraft;
  atr14: number | null;
  isDisposed?: () => boolean;
  visibleRange: string;
};

export function useChartPlanLevels(options: PlanLevelsOptions) {
  const { series, containerRef, plan, atr14, isDisposed } = options;
  const linesRef = useRef<PlanPriceLine[]>([]);

  useLayoutEffect(() => {
    if (!series || !plan || isDisposed?.()) return;
    const created = buildPlanPriceLines(series, plan, atr14);
    linesRef.current = created;
    return () => {
      if (!isDisposed?.()) {
        for (const item of created) {
          try { series.removePriceLine(item.line); } catch { /* disposed */ }
        }
      }
      linesRef.current = [];
    };
  }, [series, plan, atr14, isDisposed]);

  const hasPlanLines = usePlanLineVisibility(options, linesRef);
  return { ...usePlanLevelDragging({ containerRef, series, plan, linesRef }), hasPlanLines };
}

function usePlanLineVisibility({ series, containerRef, plan, atr14, isDisposed, visibleRange }: PlanLevelsOptions,
  linesRef: RefObject<PlanPriceLine[]>) {
  const [hasPlanLines, setHasPlanLines] = useState(false);
  useLayoutEffect(() => {
    const node = containerRef.current;
    const lines = linesRef.current.filter((item) => item.target);
    if (!series || !node || !lines.length || isDisposed?.()) { setHasPlanLines(false); return; }
    let frame = 0;
    const update = () => {
      if (isDisposed?.()) return;
      const height = series.getPane().getHeight();
      setHasPlanLines(lines.some(({ price }) => {
        const position = series.priceToCoordinate(price);
        return position !== null && position >= 0 && position <= height;
      }));
    };
    const schedule = () => { cancelAnimationFrame(frame); frame = requestAnimationFrame(update); };
    schedule();
    node.addEventListener("pointerup", schedule);
    const resize = new ResizeObserver(schedule);
    resize.observe(node);
    return () => { cancelAnimationFrame(frame); resize.disconnect(); node.removeEventListener("pointerup", schedule); };
  }, [series, containerRef, plan, atr14, isDisposed, visibleRange, linesRef]);
  return hasPlanLines;
}
