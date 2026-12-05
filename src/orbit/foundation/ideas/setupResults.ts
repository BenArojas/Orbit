import type { NearMissResult, SetupEvaluation, SetupEvidence, SetupResult } from "@/types/ideaSetup";
import { playbookNames, type Analysis, type Candidate, type PlaybookId } from "./api";

export const setupPlaybookOrder = Object.keys(playbookNames) as PlaybookId[];

const priceEvidence: Record<PlaybookId, { rule: string; reason: string; reference: string; close: string }> = {
  lpb: { rule: "close_above_prior_high", reason: "Closed above the prior session’s high.", reference: "Prior session high", close: "Close" },
  bo: { rule: "close_above_base_high", reason: "Closed above the top of its base.", reference: "Base high", close: "Close" },
  bor: { rule: "daily_close_holds_level", reason: "Closed at or above the prior breakout level.", reference: "Breakout level", close: "Close" },
  ath: { rule: "daily_close_holds_old_ath", reason: "Closed above the former all-time high.", reference: "Former all-time high", close: "Close" },
  orb: { rule: "close_above_opening_high", reason: "Closed above the opening range high.", reference: "Opening range high", close: "Intraday close" },
};
const price = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

export function setupResults(candidates: readonly Candidate[], analyses: readonly (Analysis | undefined)[], active: readonly PlaybookId[]): SetupResult[] {
  return candidates.flatMap((candidate, index) => {
    const evaluations = analyses[index]?.playbooks ?? [];
    const matches = active.flatMap((id) => evaluations.filter((entry) => entry.id === id && entry.match === true));
    return matches.length ? [{ candidate, matches }] : [];
  });
}

export function setupEvidence(evaluation: SetupEvaluation): SetupEvidence {
  const context = priceEvidence[evaluation.id];
  const rule = evaluation.rules.find((entry) => entry.rule === context.rule && entry.pass === true);
  if (!rule || typeof rule.value !== "number" || typeof rule.required !== "number") {
    return { reason: "Met the playbook’s rules on completed bars.", metrics: [] };
  }
  return { reason: context.reason, metrics: [
    { label: context.close, value: price.format(rule.value) },
    { label: context.reference, value: price.format(rule.required), reference: true },
    { label: "Above reference", value: price.format(rule.value - rule.required) },
  ] };
}


export function setupCoverage(analysis: Analysis | undefined, active: readonly PlaybookId[]) {
  if (!analysis) return "unavailable";
  const decisions = active.map((id) => analysis.playbooks.find((entry) => entry.id === id)?.match);
  if (decisions.some((match) => match === true)) return "evaluated";
  const hasPrices = analysis.coverage.daily > 0 || analysis.coverage.weekly > 0;
  if (!hasPrices) return "unavailable";
  return decisions.every((match) => match === false) ? "evaluated" : "incomplete";
}

export function nearMissResults(
  candidates: readonly Candidate[],
  analyses: readonly (Analysis | undefined)[],
  active: readonly PlaybookId[],
): NearMissResult[] {
  const out: NearMissResult[] = [];
  candidates.forEach((candidate, index) => {
    const evaluations = analyses[index]?.playbooks ?? [];
    const hasMatch = active.some((id) => evaluations.some((e) => e.id === id && e.match === true));
    if (hasMatch) return;
    const misses = active.flatMap((id) =>
      evaluations.filter((e) => {
        if (e.id !== id || e.match !== false) return false;
        if (typeof e.near_miss === "boolean") return e.near_miss;
        const failed = e.rules.filter((r) => r.pass === false);
        const unknown = e.rules.filter((r) => r.pass === null);
        return failed.length === 1 && unknown.length === 0;
      }),
    );
    if (!misses.length) return;
    misses.sort((a, b) => (a.proximity_pct ?? 999) - (b.proximity_pct ?? 999));
    const best = misses[0];
    const failedRule = best.rules.find((r) => r.pass === false)?.rule ?? "rule";
    out.push({
      candidate,
      evaluation: best,
      proximityPct: best.proximity_pct ?? null,
      missingSummary: best.missing_summary ?? `1 rule away (${failedRule}).`,
    });
  });
  return out.sort((a, b) => (a.proximityPct ?? 999) - (b.proximityPct ?? 999));
}
