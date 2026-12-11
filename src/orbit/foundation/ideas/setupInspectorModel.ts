import type { SetupEvaluation, SetupResultFilter, SetupScanOutcome, SetupScanRow } from "@/types/ideaSetup";
import { playbookNames, type PlaybookId, type Posture, type Rule } from "./api";

const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const plain = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
type Format = "currency" | "percent" | "ratio" | "days" | "weeks" | "minutes" | "cents" | "plain";
type RuleDisplay = { label: string; condition?: string; observed?: Format; required?: Format };

const displays: Record<string, RuleDisplay> = {
  market_posture: { label: "Market stance", condition: "Allowed in", observed: "plain" },
  published_rs: { label: "Published RS", condition: "At least" },
  above_sma_50: { label: "Close", observed: "currency", condition: "Above 50-day SMA", required: "currency" },
  above_sma_200: { label: "Close", observed: "currency", condition: "Above 200-day SMA", required: "currency" },
  sma_50_above_200: { label: "50-day SMA", observed: "currency", condition: "Above 200-day SMA", required: "currency" },
  weekly_ema_zone_percent: { label: "Distance from weekly EMA zone", observed: "percent", condition: "At most", required: "percent" },
  close_above_prior_high: { label: "Close", observed: "currency", condition: "Above prior-session high", required: "currency" },
  base_days: { label: "Base length", observed: "days", condition: "Exactly", required: "days" },
  base_range_percent: { label: "Base range", observed: "percent", condition: "At most", required: "percent" },
  close_above_base_high: { label: "Close", observed: "currency", condition: "Above base high", required: "currency" },
  break_volume_ratio: { label: "Breakout volume vs. average", observed: "ratio", condition: "At least", required: "ratio" },
  stop_distance_percent: { label: "Stop distance", observed: "percent", condition: "Above 0% and at most", required: "percent" },
  verified_recent_breakout: { label: "Verified breakout age", observed: "days", condition: "Within", required: "days" },
  retest_distance_percent: { label: "Distance from retest level", observed: "percent", condition: "At most", required: "percent" },
  daily_close_holds_level: { label: "Daily close", observed: "currency", condition: "At or above breakout level", required: "currency" },
  verified_ath_history: { label: "All-time-high history verified" },
  new_high_within_weeks: { label: "New high date", condition: "Within", required: "weeks" },
  daily_close_holds_old_ath: { label: "Daily close", observed: "currency", condition: "Above former all-time high", required: "currency" },
  news_or_earnings_gap: { label: "Qualifying news or earnings gap" },
  opening_high_set: { label: "Opening high", observed: "currency", condition: "Defined within", required: "minutes" },
  close_above_opening_high: { label: "Intraday close", observed: "currency", condition: "Above opening high", required: "currency" },
  above_session_vwap: { label: "Intraday close", observed: "currency", condition: "Above session VWAP", required: "currency" },
  spread_cents: { label: "Spread", observed: "cents", condition: "At most", required: "cents" },
};

export function setupRowOutcome(row: SetupScanRow): SetupScanOutcome {
  if (row.match) return "matched";
  if (row.near) return "near";
  return row.complete ? "no-match" : "needs-data";
}

export function setupOutcomeLabel(outcome: SetupScanOutcome) {
  return { matched: "Matched", near: "1 rule away", "no-match": "No match", "needs-data": "Needs data", off: "Off in this market" }[outcome];
}

export function filterSetupRows(rows: readonly SetupScanRow[], filter: SetupResultFilter) {
  if (filter === "scanned") return rows;
  return rows.filter((row) => filter === "matches" ? !!row.match : !!row.near);
}

export function setupPlaybookOutcome(evaluation: SetupEvaluation | undefined, enabled: boolean): SetupScanOutcome {
  if (!enabled) return "off";
  if (evaluation?.match === true) return "matched";
  if (evaluation?.near_miss) return "near";
  return evaluation?.match === false ? "no-match" : "needs-data";
}

function words(value: string) {
  return value.replace(/_/g, " ").replace(/^./, (letter) => letter.toUpperCase());
}

function displayValue(value: unknown, format: Format = "plain"): string {
  if (value == null) return "Unavailable";
  if (typeof value === "number") {
    if (format === "currency") return usd.format(value);
    const suffix = { percent: "%", ratio: "×", days: " bars", weeks: " weeks", minutes: " min", cents: "¢", plain: "" }[format];
    return plain.format(value) + suffix;
  }
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (Array.isArray(value)) return value.length ? value.map((item) => words(String(item))).join(", ") : "None";
  if (typeof value === "object") return Object.entries(value).map(([key, item]) => `${words(key)} ${displayValue(item)}`).join(", ");
  return String(value).replace(/^\{[^}]*\}\s*/, "").trim() || "Unavailable";
}

export function formatSetupRule(rule: Rule) {
  const display = displays[rule.rule];
  const rawObserved = rule.rule === "market_posture" && typeof rule.value === "string" ? words(rule.value) : rule.value;
  const observed = displayValue(rawObserved, display?.observed);
  const required = [display?.condition, rule.required != null ? displayValue(rule.required, display?.required) : null]
    .filter(Boolean).join(" ") || "Unavailable";
  const prose = typeof rule.value === "string" && observed.length > 24;
  return { label: display?.label ?? words(rule.rule), observed, required, prose };
}

export function setupAgentEvidence(row: SetupScanRow, chosen: PlaybookId, outcome: SetupScanOutcome, posture?: Posture | null) {
  const evaluation = row.analysis?.playbooks.find(({ id }) => id === chosen);
  const coverage = row.analysis
    ? `Price history: ${row.analysis.coverage.daily} daily bars, ${row.analysis.coverage.weekly} weekly bars, ${athCoverageSummary(row.analysis.coverage.ath).label}`
    : row.issue ? `Price history issue: ${row.issue}` : null;
  const rules = evaluation?.rules.map((rule) => {
    const { label, observed, required } = formatSetupRule(rule);
    const status = outcome === "off" ? "off in this market" : rule.pass == null ? "unavailable" : rule.pass ? "pass" : "fail";
    return `${label}: observed ${observed}, required ${required}, ${status}`;
  });
  return [
    `Playbook: ${playbookNames[chosen]} (${setupOutcomeLabel(outcome)})`,
    posture ? `Market stance: ${words(posture)}` : null,
    coverage,
    ...(rules ?? []),
  ].filter(Boolean).join(". ").slice(0, 1600);
}

export function buildSetupScanRows(
  scanned: readonly {
    candidate: SetupScanRow["candidate"];
    query: { data?: SetupScanRow["analysis"]; isError: boolean; error: unknown };
    coverage: string;
  }[],
  matches: readonly { candidate: SetupScanRow["candidate"]; matches: SetupEvaluation[] }[],
  nearMisses: readonly { candidate: SetupScanRow["candidate"]; evaluation: SetupEvaluation; proximityPct: number | null; missingSummary: string }[],
  active: readonly PlaybookId[],
): SetupScanRow[] {
  const matchByConid = new Map(matches.map((item) => [item.candidate.conid, item.matches[0]]));
  const nearByConid = new Map(nearMisses.map((item) => [item.candidate.conid, item]));
  return scanned.flatMap(({ candidate, query, coverage }) => {
    if (!query.data && !query.isError) return [];
    const match = matchByConid.get(candidate.conid);
    const near = nearByConid.get(candidate.conid);
    const hasMissingActive = query.data?.playbooks.some((p) => active.includes(p.id) && p.match === null) ?? false;
    const complete = !!query.data && coverage === "evaluated" && (!!match || !hasMissingActive);
    const issue = query.isError ? (query.error instanceof Error ? query.error.message : "Price history unavailable") : undefined;
    return [{ candidate, analysis: query.data, match, near, complete, issue }];
  });
}

export function defaultSetupPlaybook(row: SetupScanRow, active: readonly PlaybookId[]): PlaybookId {
  if (row.match) return row.match.id;
  if (row.near) return row.near.evaluation.id;
  return active[0] ?? "lpb";
}

export function athCoverageSummary(ath: string): { label: string; warn: boolean } {
  if (ath === "complete") return { label: "All-time-high history complete", warn: false };
  if (ath === "partial") return { label: "All-time-high history partial", warn: true };
  return { label: "All-time-high history unavailable", warn: true };
}
