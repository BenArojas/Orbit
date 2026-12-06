import { useEffect, useRef, useState, type RefObject } from "react";
import type { ISeriesApi } from "lightweight-charts";
import type { ChartPlanLevelDraft } from "@/types/chartPlanOverlay";
import { roundTick, type DragTarget, type PlanPriceLine } from "./chartPlanPriceLines";

function createPointerHandlers(
  node: HTMLDivElement,
  series: ISeriesApi<"Candlestick">,
  plan: ChartPlanLevelDraft,
  linesRef: { current: PlanPriceLine[] },
  draggingRef: { current: DragTarget | null },
  setDragging: (target: DragTarget | null) => void,
) {
  const onDown = (event: PointerEvent) => {
    const y = event.clientY - node.getBoundingClientRect().top;
    const hit = linesRef.current.find((item) => {
      if (!item.target) return false;
      const coord = series.priceToCoordinate(item.price);
      return coord != null && Math.abs(coord - y) <= 7;
    });
    if (!hit?.target) return;
    event.preventDefault();
    event.stopPropagation();
    draggingRef.current = hit.target;
    setDragging(hit.target);
  };
  const onMove = (event: PointerEvent) => {
    const active = draggingRef.current;
    if (!active) return;
    const next = series.coordinateToPrice(event.clientY - node.getBoundingClientRect().top);
    if (next == null || !Number.isFinite(next) || next <= 0) return;
    plan.onChangeLevel(active.kind, roundTick(next), active.index);
  };
  const onUp = () => {
    if (!draggingRef.current) return;
    draggingRef.current = null;
    setDragging(null);
  };
  return { onDown, onMove, onUp };
}

export function usePlanLevelDragging({ containerRef, series, plan, linesRef }: {
  containerRef: RefObject<HTMLDivElement | null>;
  series: ISeriesApi<"Candlestick"> | null;
  plan?: ChartPlanLevelDraft;
  linesRef: { current: PlanPriceLine[] };
}) {
  const [dragging, setDragging] = useState<DragTarget | null>(null);
  const draggingRef = useRef<DragTarget | null>(null);

  useEffect(() => {
    const node = containerRef.current;
    if (!node || !series || !plan) return;
    const { onDown, onMove, onUp } = createPointerHandlers(node, series, plan, linesRef, draggingRef, setDragging);
    node.addEventListener("pointerdown", onDown, true);
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    return () => {
      node.removeEventListener("pointerdown", onDown, true);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };
  }, [containerRef, series, plan, linesRef]);

  return { dragging };
}
