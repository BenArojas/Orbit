import { useEffect, useRef, useState, type RefObject } from "react";
import { LineStyle, type IPriceLine, type ISeriesApi } from "lightweight-charts";
import type { ChartPlanLevelDraft } from "@/types/chartPlanOverlay";

type DragTarget = { kind: "entry" | "stop" | "target"; index?: number };

function roundTick(price: number) {
  return Math.max(0.01, Math.round(price * 100) / 100);
}

function rMultipleLabel(entry: number, stop: number, target: number, direction: "long" | "short") {
  const unitRisk = Math.abs(entry - stop);
  if (unitRisk <= 0) return "";
  const reward = direction === "short" ? entry - target : target - entry;
  return ` · ${(reward / unitRisk).toFixed(1)}R`;
}

function buildPlanPriceLines(
  series: ISeriesApi<"Candlestick">,
  plan: ChartPlanLevelDraft,
  atr14: number | null,
): { line: IPriceLine; target?: DragTarget; price: number }[] {
  const out: { line: IPriceLine; target?: DragTarget; price: number }[] = [];
  const riskText = plan.riskBudget != null ? ` · $${plan.riskBudget.toFixed(0)} risk` : "";
  const sharesText = plan.shares != null ? ` · ${plan.shares} sh` : "";

  if (plan.entry != null && plan.entry > 0) {
    out.push({
      price: plan.entry,
      target: { kind: "entry" },
      line: series.createPriceLine({
        price: plan.entry,
        color: "#3b82f6",
        lineWidth: 2,
        lineStyle: LineStyle.Solid,
        axisLabelVisible: true,
        title: `Entry${sharesText}${riskText}`,
      }),
    });
    if (atr14 != null && atr14 > 0) {
      const sign = plan.direction === "short" ? 1 : -1;
      for (const mult of [1, 1.5]) {
        const guide = roundTick(plan.entry + sign * atr14 * mult);
        out.push({
          price: guide,
          line: series.createPriceLine({
            price: guide,
            color: "#94a3b8",
            lineWidth: 1,
            lineStyle: LineStyle.SparseDotted,
            axisLabelVisible: false,
            title: `${mult}x Normal Swing (ATR)`,
          }),
        });
      }
    }
  }
  if (plan.stop != null && plan.stop > 0) {
    out.push({
      price: plan.stop,
      target: { kind: "stop" },
      line: series.createPriceLine({
        price: plan.stop,
        color: "#ef4444",
        lineWidth: 2,
        lineStyle: LineStyle.Solid,
        axisLabelVisible: true,
        title: `Stop${riskText}`,
      }),
    });
  }
  plan.targets.forEach((price, index) => {
    if (!Number.isFinite(price) || price <= 0) return;
    const rTag = plan.entry != null && plan.stop != null
      ? rMultipleLabel(plan.entry, plan.stop, price, plan.direction)
      : "";
    out.push({
      price,
      target: { kind: "target", index },
      line: series.createPriceLine({
        price,
        color: "#22c55e",
        lineWidth: 2,
        lineStyle: LineStyle.Solid,
        axisLabelVisible: true,
        title: `Target ${index + 1}${rTag}`,
      }),
    });
  });
  return out;
}

export function useChartPlanLevels({
  series,
  containerRef,
  plan,
  atr14,
}: {
  series: ISeriesApi<"Candlestick"> | null;
  containerRef: RefObject<HTMLDivElement | null>;
  plan?: ChartPlanLevelDraft;
  atr14: number | null;
}) {
  const [dragging, setDragging] = useState<DragTarget | null>(null);
  const draggingRef = useRef<DragTarget | null>(null);
  const linesRef = useRef<{ line: IPriceLine; target?: DragTarget; price: number }[]>([]);

  useEffect(() => {
    if (!series || !plan) return;
    const created = buildPlanPriceLines(series, plan, atr14);
    linesRef.current = created;
    return () => {
      for (const item of created) {
        try { series.removePriceLine(item.line); } catch { /* disposed */ }
      }
      linesRef.current = [];
    };
  }, [series, plan, atr14]);

  useEffect(() => {
    const node = containerRef.current;
    if (!node || !series || !plan) return;
    const onDown = (event: PointerEvent) => {
      const rect = node.getBoundingClientRect();
      const y = event.clientY - rect.top;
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
      const rect = node.getBoundingClientRect();
      const next = series.coordinateToPrice(event.clientY - rect.top);
      if (next == null || !Number.isFinite(next) || next <= 0) return;
      plan.onChangeLevel(active.kind, roundTick(next), active.index);
    };
    const onUp = () => {
      if (!draggingRef.current) return;
      draggingRef.current = null;
      setDragging(null);
    };
    node.addEventListener("pointerdown", onDown, true);
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    return () => {
      node.removeEventListener("pointerdown", onDown, true);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };
  }, [containerRef, series, plan]);

  return { dragging };
}
