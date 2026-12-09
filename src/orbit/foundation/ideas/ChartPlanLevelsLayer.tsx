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
  visibleRange,
}: {
  series: ISeriesApi<"Candlestick"> | null;
  containerRef: RefObject<HTMLDivElement | null>;
  plan?: ChartPlanLevelDraft;
  atr14: number | null;
  isDisposed?: () => boolean;
  visibleRange: string;
}) {
  const { dragging, hasPlanLines } = useChartPlanLevels({ series, containerRef, plan, atr14, isDisposed, visibleRange });
  if (!plan) return null;
  const hasPrice = [plan.entry, plan.stop, ...plan.targets].some((price) => price !== null && price > 0);
  const rLevels = plan.entry != null && plan.stop != null && Math.abs(plan.entry - plan.stop) > 0
    ? [1, 2, 3].map((mult) => {
        const risk = Math.abs(plan.entry! - plan.stop!);
        const price = plan.direction === "short" ? plan.entry! - risk * mult : plan.entry! + risk * mult;
        return { mult, price: Math.max(0.01, price) };
      })
    : [];
  return (
    <div className="chart-plan-levels-strip" role="status" aria-label="Chart plan levels">
      {hasPlanLines && <span>Drag a plan line to adjust its price.</span>}
      {!hasPrice && <span>Plan lines appear as you enter prices.</span>}
      {rLevels.length > 0 && (
        <span className="live-mono">
          {rLevels.map((r) => `${r.mult}R $${r.price.toFixed(2)}`).join(" · ")}
        </span>
      )}
      {dragging && <strong>Moving {dragging.kind}…</strong>}
    </div>
  );
}
