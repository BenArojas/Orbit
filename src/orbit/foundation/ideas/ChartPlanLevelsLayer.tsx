import type { RefObject } from "react";
import type { ISeriesApi } from "lightweight-charts";
import type { ChartPlanLevelDraft } from "@/types/chartPlanOverlay";
import { useChartPlanLevels } from "./useChartPlanLevels";

export function ChartPlanLevelsLayer({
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
  const { dragging } = useChartPlanLevels({ series, containerRef, plan, atr14, isDisposed });
  if (!plan) return null;
  const rLevels = plan.entry != null && plan.stop != null && Math.abs(plan.entry - plan.stop) > 0
    ? [1, 2, 3].map((mult) => {
        const risk = Math.abs(plan.entry! - plan.stop!);
        const price = plan.direction === "short" ? plan.entry! - risk * mult : plan.entry! + risk * mult;
        return { mult, price: Math.max(0.01, price) };
      })
    : [];
  return (
    <div className="chart-plan-levels-strip" role="status" aria-label="Chart plan levels">
      <span>Drag Entry, Stop, or Target lines directly on the chart.</span>
      {rLevels.length > 0 && (
        <span className="live-mono">
          {rLevels.map((r) => `${r.mult}R $${r.price.toFixed(2)}`).join(" · ")}
        </span>
      )}
      {dragging && <strong>Moving {dragging.kind}…</strong>}
    </div>
  );
}
