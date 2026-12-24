import type { DebriefMetrics } from "@/types/agent";
import type { PreMarketMetrics } from "@/types/agentBrief";
import type {
  AgentDockTab,
  AgentDockWidthBounds,
  BentoMetricTile,
  BentoTone,
  DockAutoTabEvent,
} from "@/types/agentDock";
import type { RegisteredReview, ReviewFinding, ReviewSnapshot } from "@/types/agentReview";

export const DOCK_WIDTH_BOUNDS: AgentDockWidthBounds = {
  min: 420,
  max: 540,
  defaultWidth: 460,
  step: 16,
};

export function clampDockWidth(width: number | undefined | null): number {
  if (typeof width !== "number" || !Number.isFinite(width)) return DOCK_WIDTH_BOUNDS.defaultWidth;
  return Math.min(DOCK_WIDTH_BOUNDS.max, Math.max(DOCK_WIDTH_BOUNDS.min, Math.round(width)));
}

export function resolveAutoDockTab(event: DockAutoTabEvent): AgentDockTab {
  if (event.type === "review_requested") return "audit";
  if (event.type === "coaching_requested") return "brief";
  return "copilot";
}

function reviewStatusTone(snapshot?: ReviewSnapshot): BentoTone {
  if (!snapshot) return "neutral";
  if (snapshot.status === "changed" || snapshot.status === "insufficient") return "warn";
  if (snapshot.status === "unavailable") return "down";
  if (snapshot.findings.some((f) => f.severity === "risk")) return "down";
  return snapshot.findings.some((f) => f.severity === "warning") ? "warn" : "up";
}

function reviewStatusValue(snapshot?: ReviewSnapshot): string {
  if (!snapshot) return "Checking";
  if (snapshot.status === "changed") return "Updated";
  if (snapshot.status === "insufficient") return "Loading";
  if (snapshot.status === "unavailable") return "Expired";
  const riskCount = snapshot.findings.filter((f) => f.severity === "risk").length;
  const warnCount = snapshot.findings.filter((f) => f.severity === "warning").length;
  if (riskCount > 0) return `${riskCount} Risk`;
  if (warnCount > 0) return `${warnCount} Warn`;
  return snapshot.findings.length > 0 ? `${snapshot.findings.length} Checked` : "Clear";
}

function shortScopeLabel(target: RegisteredReview): string {
  if (!("selection" in target)) return "Local draft";
  const kind = target.selection.kind;
  if (kind === "setup") return "Setup";
  if (kind === "chart") return target.selection.timeframe ? `Chart ${target.selection.timeframe}` : "Chart";
  if (kind === "plan") return `Plan v${target.selection.revision}`;
  return "Scenario";
}

function primaryFocusTiles(primary?: ReviewFinding): BentoMetricTile[] {
  if (!primary) return [];
  const sublabel = primary.severity === "risk" ? "High priority" : primary.severity === "warning" ? "Review carefully" : "Informational";
  const tone: BentoTone = primary.severity === "risk" ? "down" : primary.severity === "warning" ? "warn" : "neutral";
  const out: BentoMetricTile[] = [{ id: "focus", label: "Primary focus", value: primary.title, sublabel, tone }];
  if (primary.recheck) out.push({ id: "next", label: "Next check", value: primary.recheck, tone: "neutral" });
  return out;
}

export function buildReviewBentoTiles(target: RegisteredReview, snapshot?: ReviewSnapshot): BentoMetricTile[] {
  const findings = snapshot?.findings ?? [];
  const countLabel = snapshot ? `${findings.length} finding${findings.length === 1 ? "" : "s"}` : "Local rule check";
  return [
    { id: "status", label: "Audit status", value: reviewStatusValue(snapshot), sublabel: countLabel, tone: reviewStatusTone(snapshot), mono: true },
    { id: "scope", label: "Target", value: shortScopeLabel(target), sublabel: target.label.split(" · ")[0] || "Active workspace", tone: "accent" },
    ...primaryFocusTiles(findings[0]),
  ];
}

function stanceTone(posture: PreMarketMetrics["posture"]): BentoTone {
  if (posture === "healthy") return "up";
  if (posture === "selective") return "warn";
  if (posture === "defensive") return "down";
  return "neutral";
}

export function buildPreMarketBentoTiles(metrics: PreMarketMetrics): BentoMetricTile[] {
  const stance = metrics.posture ? metrics.posture[0].toUpperCase() + metrics.posture.slice(1) : "Unassessed";
  const leaders = metrics.leading_sectors.length ? `Leaders: ${metrics.leading_sectors.slice(0, 2).join(", ")}` : undefined;
  const setups = metrics.top_matched_symbols.length ? metrics.top_matched_symbols.slice(0, 3).join(", ") : "Active watchlist";
  const earningsSub = metrics.earnings_within_5d.length ? metrics.earnings_within_5d.slice(0, 3).join(", ") : "None flagged";
  return [
    { id: "stance", label: "Market stance", value: stance, sublabel: leaders, tone: stanceTone(metrics.posture) },
    { id: "watched", label: "Watched plans", value: String(metrics.watching_plans), sublabel: setups, tone: "accent", mono: true },
    { id: "overnight", label: "Overnight / alerts", value: `${metrics.overnight_open_plans} / ${metrics.active_alerts}`, sublabel: "Open plans · active alerts", tone: metrics.active_alerts > 0 ? "warn" : "neutral", mono: true },
    { id: "earnings", label: "Earnings ≤ 5d", value: String(metrics.earnings_within_5d.length), sublabel: earningsSub, tone: metrics.earnings_within_5d.length > 0 ? "warn" : "neutral", mono: true },
  ];
}

function netTone(rawUsd: string): BentoTone {
  const parsed = Number.parseFloat(rawUsd.replace(/[^0-9.-]/g, ""));
  if (!Number.isFinite(parsed) || parsed === 0) return "neutral";
  return parsed > 0 ? "up" : "down";
}

export function buildDebriefBentoTiles(metrics: DebriefMetrics): BentoMetricTile[] {
  const total = metrics.followed_plan_count + metrics.deviated_count;
  const adherenceTone: BentoTone = total === 0 ? "neutral" : metrics.deviated_count === 0 ? "up" : "warn";
  const closedSub = metrics.unmatched_count > 0 ? `${metrics.unmatched_count} unmatched` : `${metrics.open_trades} still open`;
  const avgSub = metrics.avg_slippage_cents ? `Slippage ${metrics.avg_slippage_cents}¢` : "Per closed trade";
  return [
    { id: "closed", label: "Closed trades", value: String(metrics.closed_trades), sublabel: closedSub, tone: metrics.unmatched_count > 0 ? "warn" : "neutral", mono: true },
    { id: "net", label: "Net realized", value: `$${metrics.net_realized_usd}`, sublabel: metrics.session_date, tone: netTone(metrics.net_realized_usd), mono: true },
    { id: "avg-r", label: "Average R", value: metrics.average_r !== null ? `${metrics.average_r} R` : "—", sublabel: avgSub, tone: metrics.average_r !== null ? netTone(metrics.average_r) : "neutral", mono: true },
    { id: "adherence", label: "Plan adherence", value: total > 0 ? `${metrics.followed_plan_count} / ${total}` : "0 / 0", sublabel: metrics.deviated_count > 0 ? `${metrics.deviated_count} deviated` : "On plan", tone: adherenceTone, mono: true },
  ];
}
