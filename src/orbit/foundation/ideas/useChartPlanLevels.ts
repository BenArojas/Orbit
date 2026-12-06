import { useLayoutEffect, useRef, type RefObject } from "react";
import type { ISeriesApi } from "lightweight-charts";
import type { ChartPlanLevelDraft } from "@/types/chartPlanOverlay";
import { buildPlanPriceLines, type PlanPriceLine } from "./chartPlanPriceLines";
import { usePlanLevelDragging } from "./usePlanLevelDragging";

export function useChartPlanLevels({
  series,
  containerRef,
  plan,
  atr14,
  isDisposed,
}: {
  series: ISeriesApi<"Candlestick"> | null;
  containerRef: RefObject<HTMLDivElement | null>;
  plan?: ChartPlanLevelDraft;
  atr14: number | null;
  isDisposed?: () => boolean;
}) {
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

  return usePlanLevelDragging({ containerRef, series, plan, linesRef });
}
