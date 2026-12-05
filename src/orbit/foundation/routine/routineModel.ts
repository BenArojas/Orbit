import type { RoutinePhase, RoutineStep } from "@/types/routine";

export const ROUTINE_PHASE_LABELS: Record<RoutinePhase, string> = {
  pre_market: "Pre-Market",
  open: "Open",
  close: "Close",
};

export function detectMarketPhase(now: Date = new Date()): RoutinePhase {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York",
    hour: "numeric",
    minute: "numeric",
    hour12: false,
  }).formatToParts(now);
  const hour = Number(parts.find((p) => p.type === "hour")?.value ?? 10);
  const minute = Number(parts.find((p) => p.type === "minute")?.value ?? 0);
  const mins = hour * 60 + minute;
  if (mins < 9 * 60 + 30) return "pre_market";
  if (mins < 15 * 60 + 30) return "open";
  return "close";
}

export function tradingDateKey(now: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/New_York",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(now);
}

export const ROUTINE_STEPS: readonly RoutineStep[] = [
  {
    id: "pre_scanner",
    phase: "pre_market",
    title: "Scan gappers & unusual volume",
    description: "Check whole-market presets and earnings badges before the bell.",
    path: "/ideas?tab=Scanner",
    ctaLabel: "Open Scanner",
  },
  {
    id: "pre_setups",
    phase: "pre_market",
    title: "Review Matching & Almost Ready setups",
    description: "Check 1-rule-away candidates and sector leadership.",
    path: "/ideas?tab=Setups",
    ctaLabel: "Open Setups",
  },
  {
    id: "open_alerts",
    phase: "open",
    title: "Watch live <1s price alerts",
    description: "Convert triggered price/VWAP alerts directly into drafted plans.",
    path: "/ideas?tab=Alerts",
    ctaLabel: "Open Alerts",
  },
  {
    id: "open_plans",
    phase: "open",
    title: "Preflight & arm today's plans",
    description: "Verify earnings guardrails, correlation warnings, and position sizing.",
    path: "/plans",
    ctaLabel: "Open Plans",
  },
  {
    id: "close_live",
    phase: "close",
    title: "Audit portfolio heat & stops",
    description: "Confirm all open positions are protected and check SPY beta exposure.",
    path: "/live",
    ctaLabel: "Open Live",
  },
  {
    id: "close_review",
    phase: "close",
    title: "Log end-of-day trade review",
    description: "Review fills, playbook execution, and rule adherence.",
    path: "/review",
    ctaLabel: "Open Review",
  },
];
