import { LineStyle, type IPriceLine, type ISeriesApi } from "lightweight-charts";
import type { ChartPlanLevelDraft } from "@/types/chartPlanOverlay";

export type DragTarget = { kind: "entry" | "stop" | "target"; index?: number };
export type PlanPriceLine = { line: IPriceLine; target?: DragTarget; price: number };

export function roundTick(price: number) {
  return Math.max(0.01, Math.round(price * 100) / 100);
}

function rMultipleLabel(entry: number, stop: number, target: number, direction: "long" | "short") {
  const unitRisk = Math.abs(entry - stop);
  if (unitRisk <= 0) return "";
  const reward = direction === "short" ? entry - target : target - entry;
  return ` · ${(reward / unitRisk).toFixed(1)}R`;
}

function addEntryLines(series: ISeriesApi<"Candlestick">, plan: ChartPlanLevelDraft, atr14: number | null, out: PlanPriceLine[]) {
  if (plan.entry == null || plan.entry <= 0) return;
  const riskText = plan.riskBudget != null ? ` · $${plan.riskBudget.toFixed(0)} risk` : "";
  const sharesText = plan.shares != null ? ` · ${plan.shares} sh` : "";
  out.push({ price: plan.entry, target: { kind: "entry" }, line: series.createPriceLine({
    price: plan.entry, color: "#3b82f6", lineWidth: 2, lineStyle: LineStyle.Solid,
    axisLabelVisible: true, title: `Entry${sharesText}${riskText}`,
  }) });
  if (atr14 == null || atr14 <= 0) return;
  const sign = plan.direction === "short" ? 1 : -1;
  for (const mult of [1, 1.5]) {
    const guide = roundTick(plan.entry + sign * atr14 * mult);
    out.push({ price: guide, line: series.createPriceLine({
      price: guide, color: "#94a3b8", lineWidth: 1, lineStyle: LineStyle.SparseDotted,
      axisLabelVisible: false, title: `${mult}x Normal Swing (ATR)`,
    }) });
  }
}

function addStopLine(series: ISeriesApi<"Candlestick">, plan: ChartPlanLevelDraft, out: PlanPriceLine[]) {
  if (plan.stop == null || plan.stop <= 0) return;
  const riskText = plan.riskBudget != null ? ` · $${plan.riskBudget.toFixed(0)} risk` : "";
  out.push({ price: plan.stop, target: { kind: "stop" }, line: series.createPriceLine({
    price: plan.stop, color: "#ef4444", lineWidth: 2, lineStyle: LineStyle.Solid,
    axisLabelVisible: true, title: `Stop${riskText}`,
  }) });
}

function addTargetLines(series: ISeriesApi<"Candlestick">, plan: ChartPlanLevelDraft, out: PlanPriceLine[]) {
  plan.targets.forEach((price, index) => {
    if (!Number.isFinite(price) || price <= 0) return;
    const rTag = plan.entry != null && plan.stop != null
      ? rMultipleLabel(plan.entry, plan.stop, price, plan.direction) : "";
    out.push({ price, target: { kind: "target", index }, line: series.createPriceLine({
      price, color: "#22c55e", lineWidth: 2, lineStyle: LineStyle.Solid,
      axisLabelVisible: true, title: `Target ${index + 1}${rTag}`,
    }) });
  });
}

export function buildPlanPriceLines(series: ISeriesApi<"Candlestick">, plan: ChartPlanLevelDraft, atr14: number | null) {
  const out: PlanPriceLine[] = [];
  addEntryLines(series, plan, atr14, out);
  addStopLine(series, plan, out);
  addTargetLines(series, plan, out);
  return out;
}
