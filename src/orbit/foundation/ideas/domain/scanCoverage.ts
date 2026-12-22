import type { DiscoveryRow, DiscoveryState } from "@/types/ideasDiscovery";
import type { Evidence } from "@/types/marketScanner";

const filterReasons = new Map([
  ["price_below_min", "Price below minimum"],
  ["adv_below_min", "20-day dollar volume below minimum"],
  ["range_below_min", "Daily range below minimum"],
  ["range_above_max", "Daily range above maximum"],
  ["missing_price", "Waiting for a quote"],
  ["missing_adv_20d", "Missing 20 days of dollar volume"],
  ["missing_range_pct", "Waiting for the daily range"],
]);

export function scannerFilterLabel(evidence: Pick<Evidence, "filter_state" | "filter_reasons"> | null) {
  if (!evidence || evidence.filter_state === "pending") return "Checking filters";
  if (evidence.filter_state === "verified") return "Passed filters";
  for (const reason of evidence.filter_reasons) {
    const label = filterReasons.get(reason);
    if (label) return label;
  }
  return evidence.filter_state === "filtered" ? "Outside scanner filters" : "Missing filter data";
}

function missingInput(row: DiscoveryRow) {
  const evidence = row.evidence;
  if (!evidence || evidence.missing.includes("daily_history")) return "daily history";
  if (evidence.filter_state === "missing") {
    if (evidence.filter_reasons.includes("missing_price")) return "a quote";
    if (evidence.filter_reasons.includes("missing_adv_20d")) return "20 days of dollar volume";
    if (evidence.filter_reasons.includes("missing_range_pct")) return "the daily range";
  }
  return "playbook data";
}

export function missingEvidenceMessage(row: DiscoveryRow) {
  return `Needs ${missingInput(row)} to verify this setup.`;
}

export function scanCoverageMessage({ coverage, allRows, sectorSummary }: Pick<DiscoveryState,
  "coverage" | "allRows" | "sectorSummary">) {
  const { failed, deferred, ineligible, missing } = coverage;
  const groups = new Map<string, number>();
  for (const row of allRows) {
    if (row.status !== "missing" || !row.evidence) continue;
    const input = missingInput(row);
    groups.set(input, (groups.get(input) ?? 0) + 1);
  }
  const gaps = Array.from(groups, ([input, count]) => `${count} ${count === 1 ? "needs" : "need"} ${input}`);
  return [
    deferred && `${deferred} waiting for broker request capacity`,
    failed && `${failed} failed ${failed === 1 ? "check" : "checks"} scheduled for retry`,
    ineligible && `${ineligible} outside the current scan universe`,
    ...gaps,
    missing && !gaps.length && `${missing} with incomplete evidence`,
    sectorSummary.missingNames.length && `${sectorSummary.missingNames[0]} data incomplete`,
  ].filter(Boolean).join(" · ");
}
