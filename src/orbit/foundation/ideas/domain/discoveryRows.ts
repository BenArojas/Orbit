import type {
  BoardSnapshot,
  Evidence,
  PriceObservation,
} from "@/types/marketScanner";
import type { SectorRotationRow } from "@/types/sectorRotation";
import type {
  CoverageSummary,
  DiscoveryCandidate,
  DiscoveryFilters,
  DiscoveryRow,
  EvidenceStatus,
  SectorAheadSummary,
  SelectionState,
} from "@/types/ideasDiscovery";
import type { ComparisonReason } from "@/types/setupComparison";
import type { CandidatePool, PlaybookId } from "../api";
import { nearMissResults, setupPlaybookOrder } from "../setupResults";
import { missingEvidenceMessage, scannerFilterLabel } from "./scanCoverage";

export const BOARD_INTERVAL_MS = 20_000;
export const DISCOVERY_TRADE_MAX_AGE_MS = 45_000;

const BUCKET_RANK: Record<EvidenceStatus, number> = {
  matched: 0,
  near: 1,
  no_match: 2,
  missing: 3,
  pending: 4,
};

const REFERENCE_RULES: Record<PlaybookId, { rule: string; label: string; verb: string }> = {
  lpb: { rule: "close_above_prior_high", label: "prior high", verb: "cleared the prior high" },
  bo: { rule: "close_above_base_high", label: "base high", verb: "cleared the base high" },
  bor: { rule: "daily_close_holds_level", label: "breakout level", verb: "held the breakout level" },
  ath: { rule: "daily_close_holds_old_ath", label: "former ATH", verb: "cleared the former all-time high" },
  orb: { rule: "close_above_opening_high", label: "opening high", verb: "cleared the opening range high" },
};

export function mergeCandidates(
  pool: CandidatePool | undefined,
  board: BoardSnapshot | null,
): DiscoveryCandidate[] {
  const byConid = new Map<number, DiscoveryCandidate>();
  const rsMap = new Map<number, number>();
  if (pool?.rs?.status === "available") {
    for (const item of pool.rs.items) {
      if (typeof item.conid === "number" && item.conid > 0 && typeof item.published_percentile === "number") {
        rsMap.set(item.conid, item.published_percentile);
      }
    }
  }
  for (const item of pool?.items ?? []) {
    if (!item.conid || item.conid <= 0) continue;
    const leader = item.leader && pool?.rs.status === "available";
    if (!leader && !item.lists.length) continue;
    byConid.set(item.conid, {
      conid: item.conid,
      symbol: item.symbol.toUpperCase(),
      name: item.name ?? null,
      fromBroker: false,
      fromLeaders: leader,
      fromWatchlists: item.lists.length > 0,
      lists: [...item.lists],
      providerRank: null,
      scanValue: null,
      rsPercentile: rsMap.get(item.conid) ?? null,
    });
  }
  for (const row of board?.rows ?? []) {
    if (!row.conid || row.conid <= 0) continue;
    const prev = byConid.get(row.conid);
    if (prev) {
      prev.fromBroker = true;
      prev.providerRank = row.provider_rank;
      prev.scanValue = row.scan_value ?? prev.scanValue;
      if (!prev.name && row.company_name) prev.name = row.company_name;
    } else {
      byConid.set(row.conid, {
        conid: row.conid,
        symbol: row.symbol.toUpperCase(),
        name: row.company_name ?? null,
        fromBroker: true,
        fromLeaders: false,
        fromWatchlists: false,
        lists: [],
        providerRank: row.provider_rank,
        scanValue: row.scan_value ?? null,
        rsPercentile: rsMap.get(row.conid) ?? null,
      });
    }
  }
  return Array.from(byConid.values());
}

export function summarizeSectors(sectors: readonly SectorRotationRow[]): SectorAheadSummary {
  const total = sectors.length || 11;
  let available = 0;
  let ahead = 0;
  const missingNames: string[] = [];
  for (const row of sectors) {
    if (row.rs_1w !== null && row.coverage !== "missing") {
      available += 1;
      if (row.rs_1w > 0) ahead += 1;
    } else {
      missingNames.push(row.name || row.symbol);
    }
  }
  return { ahead, available, total, missingNames };
}

function computeDayChange(price: PriceObservation | null): number | null {
  if (!price || (price.state !== "live" && price.state !== "delayed")) return null;
  if (price.last === null || price.prior_close === null || price.prior_close <= 0) return null;
  return Number((((price.last / price.prior_close) - 1) * 100).toFixed(2));
}

function matchesSourceFilter(cand: DiscoveryCandidate, source: DiscoveryFilters["source"]): boolean {
  if (source === "all") return true;
  if (source === "broker") return cand.fromBroker;
  if (source === "leaders") return cand.fromLeaders;
  return cand.fromWatchlists;
}

function compareNullableDesc(a: number | null, b: number | null): number {
  if (a === null && b === null) return 0;
  if (a === null) return 1;
  if (b === null) return -1;
  return b - a;
}

export function buildDiscoveryRows(input: {
  candidates: readonly DiscoveryCandidate[];
  evidenceByConid: ReadonlyMap<number, Evidence>;
  errorsByConid: ReadonlyMap<number, string>;
  pricesByConid: ReadonlyMap<number, PriceObservation>;
  sectors: readonly SectorRotationRow[];
  activePlaybooks: readonly PlaybookId[];
  sourceFilter: DiscoveryFilters["source"];
}): DiscoveryRow[] {
  const sectorStrength = new Map<string, number | null>();
  for (const s of input.sectors) sectorStrength.set(s.symbol, s.rs_1w);

  const rows: DiscoveryRow[] = [];
  for (const cand of input.candidates) {
    if (!matchesSourceFilter(cand, input.sourceFilter)) continue;
    const ev = input.evidenceByConid.get(cand.conid) ?? null;
    const price = input.pricesByConid.get(cand.conid) ?? null;
    const err = input.errorsByConid.get(cand.conid) ?? null;
    const asCandidate = {
      conid: cand.conid,
      symbol: cand.symbol,
      name: cand.name,
      lists: cand.lists,
      leader: cand.fromLeaders,
    };
    const brokerOnly = cand.fromBroker && !cand.fromLeaders && !cand.fromWatchlists;
    const requireBrokerVerified = brokerOnly || input.sourceFilter === "broker";
    const brokerFilterOk = !requireBrokerVerified || ev?.filter_state === "verified";
    const brokerFiltered = !brokerFilterOk && ev?.filter_state === "filtered";

    let matchedPlaybooks: DiscoveryRow["matchedPlaybooks"] = [];
    let nearMiss: DiscoveryRow["nearMiss"] = null;
    let status: EvidenceStatus = "pending";

    if (ev && ev.analysis) {
      const evals = ev.analysis.playbooks ?? [];
      const rawMatches = input.activePlaybooks.flatMap((id) =>
        evals.filter((e) => e.id === id && e.match === true),
      );
      if (brokerFiltered) {
        status = "no_match";
      } else if (rawMatches.length > 0 && brokerFilterOk) {
        matchedPlaybooks = rawMatches;
        status = "matched";
      } else if (!brokerFilterOk && ev.filter_state === "missing") {
        status = "missing";
      } else if (ev.quality === "missing") {
        status = "missing";
      } else {
        const nears = nearMissResults([asCandidate], [ev.analysis], input.activePlaybooks);
        if (nears.length > 0 && brokerFilterOk) {
          nearMiss = nears[0];
          status = "near";
        } else if (input.activePlaybooks.some((id) => evals.find((e) => e.id === id)?.match === null)) {
          status = "missing";
        } else {
          status = "no_match";
        }
      }
    } else if (err) {
      status = "missing";
    }

    const sectorEtf = ev?.sector_etf ?? null;
    const isEtf = ev?.sector_mapping_status === "etf" || ev?.sector_source === "etf";
    const strength = sectorEtf ? (sectorStrength.get(sectorEtf) ?? null) : null;
    const primaryPlaybook = matchedPlaybooks[0]?.id ?? nearMiss?.evaluation.id ?? null;

    rows.push({
      candidate: cand,
      asCandidate,
      evidence: ev,
      price,
      status,
      brokerFiltered,
      primaryPlaybook,
      matchedPlaybooks,
      nearMiss,
      sectorEtf,
      isEtf,
      sectorStrength5d: strength,
      dayChangePct: computeDayChange(price),
      errorCode: err,
    });
  }

  return sortDiscoveryRows(rows);
}

export function compareMatchedRows(
  a: DiscoveryRow,
  b: DiscoveryRow,
): { order: number; reason: ComparisonReason } {
  const secClassifiedA = a.sectorEtf ? 0 : 1;
  const secClassifiedB = b.sectorEtf ? 0 : 1;
  if (secClassifiedA !== secClassifiedB) {
    return { order: secClassifiedA - secClassifiedB, reason: "sector_mapping" };
  }
  const secDiff = compareNullableDesc(a.sectorStrength5d, b.sectorStrength5d);
  if (secDiff !== 0) return { order: secDiff, reason: "sector_strength" };
  const rsDiff = compareNullableDesc(
    a.evidence?.rs_percentile ?? a.candidate.rsPercentile,
    b.evidence?.rs_percentile ?? b.candidate.rsPercentile,
  );
  if (rsDiff !== 0) return { order: rsDiff, reason: "rs_percentile" };
  const symDiff = a.candidate.symbol.localeCompare(b.candidate.symbol);
  if (symDiff !== 0) return { order: symDiff, reason: "symbol_tie" };
  const conidDiff = a.candidate.conid - b.candidate.conid;
  if (conidDiff !== 0) return { order: conidDiff, reason: "conid_tie" };
  return { order: 0, reason: "equal" };
}

export function sortDiscoveryRows(rows: readonly DiscoveryRow[]): DiscoveryRow[] {
  return [...rows].sort((a, b) => {
    const bucketDiff = BUCKET_RANK[a.status] - BUCKET_RANK[b.status];
    if (bucketDiff !== 0) return bucketDiff;
    if (a.status === "near" && b.status === "near") {
      const pA = a.primaryPlaybook ? setupPlaybookOrder.indexOf(a.primaryPlaybook) : 99;
      const pB = b.primaryPlaybook ? setupPlaybookOrder.indexOf(b.primaryPlaybook) : 99;
      if (pA !== pB) return pA - pB;
      const proxA = a.nearMiss?.proximityPct ?? 999;
      const proxB = b.nearMiss?.proximityPct ?? 999;
      if (proxA !== proxB) return proxA - proxB;
    }
    return compareMatchedRows(a, b).order;
  });
}

export function filterVisibleRows(
  rows: readonly DiscoveryRow[],
  filters: Pick<DiscoveryFilters, "bucket" | "sector" | "playbook">,
): DiscoveryRow[] {
  return rows.filter((row) => {
    if (filters.bucket === "matches" && row.status !== "matched") return false;
    if (filters.bucket === "near" && row.status !== "near") return false;
    if (filters.sector) {
      if (filters.sector === "UNCLASSIFIED") {
        if (row.sectorEtf !== null || row.isEtf) return false;
      } else if (filters.sector === "ETF") {
        if (!row.isEtf) return false;
      } else if (row.sectorEtf !== filters.sector) {
        return false;
      }
    }
    if (filters.playbook !== "all") {
      const hasMatch = row.matchedPlaybooks.some((m) => m.id === filters.playbook);
      const isNear = row.nearMiss?.evaluation.id === filters.playbook;
      if (!hasMatch && !isNear) return false;
    }
    return true;
  });
}

export function deferredEvidence(code: string | null) {
  return code === "history_budget_exceeded" || code === "queue_full";
}

export function computeCoverage(
  candidates: readonly DiscoveryCandidate[],
  rows: readonly DiscoveryRow[],
): CoverageSummary {
  let matched = 0, near = 0, noMatch = 0, missing = 0, pending = 0, filtered = 0, failed = 0;
  let deferred = 0, ineligible = 0;
  for (const row of rows) {
    if (row.errorCode && !row.evidence) {
      if (row.errorCode === "not_in_universe") ineligible += 1;
      else if (deferredEvidence(row.errorCode)) deferred += 1;
      else failed += 1;
      continue;
    }
    if (row.brokerFiltered) filtered += 1;
    else if (row.status === "matched") matched += 1;
    else if (row.status === "near") near += 1;
    else if (row.status === "no_match") noMatch += 1;
    else if (row.status === "missing") missing += 1;
    else pending += 1;
  }
  const brokerCount = candidates.filter((c) => c.fromBroker).length;
  const leaderCount = candidates.filter((c) => c.fromLeaders).length;
  const watchlistCount = candidates.filter((c) => c.fromWatchlists).length;
  const rawTotal = brokerCount + leaderCount + watchlistCount;
  return {
    discovered: candidates.length,
    inScope: rows.length,
    checked: rows.length - pending - failed - deferred - ineligible,
    deferred,
    ineligible,
    matched,
    near,
    noMatch,
    missing,
    pending,
    filtered,
    failed,
    brokerCount,
    leaderCount,
    watchlistCount,
    deduplicatedCount: Math.max(0, rawTotal - candidates.length),
  };
}

export function selectCandidate(previous: SelectionState, conid: number): SelectionState {
  return {
    selectedConid: conid,
    chosenPlaybook: previous.selectedConid === conid ? previous.chosenPlaybook : null,
    droppedRow: null,
    noLongerMatches: false,
  };
}

export function setupPlaybook(row: DiscoveryRow, selection: SelectionState): PlaybookId | null {
  if (!row.evidence || row.brokerFiltered || row.status === "missing" || row.status === "pending") return null;
  const choice = selection.selectedConid === row.candidate.conid ? selection.chosenPlaybook : null;
  if (choice && row.evidence.analysis.playbooks.some((playbook) => playbook.id === choice)) return choice;
  return row.primaryPlaybook;
}

export function reconcileSelection(
  previous: SelectionState,
  visibleRows: readonly DiscoveryRow[],
  allRows: readonly DiscoveryRow[],
): SelectionState {
  if (previous.selectedConid !== null) {
    const stillVisible = visibleRows.find((r) => r.candidate.conid === previous.selectedConid);
    if (stillVisible) {
      return {
        selectedConid: stillVisible.candidate.conid,
        chosenPlaybook: previous.chosenPlaybook,
        droppedRow: null,
        noLongerMatches: false,
      };
    }
    const inAll = allRows.find((r) => r.candidate.conid === previous.selectedConid);
    if (inAll) {
      return {
        selectedConid: inAll.candidate.conid,
        chosenPlaybook: previous.chosenPlaybook,
        droppedRow: inAll,
        noLongerMatches: true,
      };
    }
    if (previous.droppedRow) {
      return previous;
    }
  }
  const first = visibleRows[0] ?? null;
  return {
    selectedConid: first?.candidate.conid ?? null,
    chosenPlaybook: null,
    droppedRow: null,
    noLongerMatches: false,
  };
}

export function liveQuoteExpiry(row: DiscoveryRow, nowMs: number): number | null {
  const price = row.price;
  if (!price || price.conid !== row.candidate.conid || price.state !== "live") return null;
  if (!Number.isFinite(price.last) || price.last === null || price.last <= 0) return null;
  const received = Date.parse(price.received_at ?? "");
  const expiry = Math.min(Date.parse(price.valid_until ?? ""), received + DISCOVERY_TRADE_MAX_AGE_MS);
  return received <= nowMs && nowMs < expiry ? expiry : null;
}

export function referenceLevelInfo(
  row: DiscoveryRow,
  playbookId: PlaybookId | null,
): { label: string; reference: number; close: number | null; distancePct: number | null } | null {
  const pid = playbookId ?? row.primaryPlaybook;
  if (!pid || !row.evidence?.analysis) return null;
  const meta = REFERENCE_RULES[pid];
  const evaluation = row.evidence.analysis.playbooks.find((p) => p.id === pid);
  const rule = evaluation?.rules.find((r) => r.rule === meta.rule);
  if (!rule || typeof rule.required !== "number" || !Number.isFinite(rule.required) || rule.required <= 0) return null;
  const livePrice =
    row.price && (row.price.state === "live" || row.price.state === "delayed") ? row.price.last : null;
  const distancePct =
    livePrice !== null ? Number((((livePrice / rule.required) - 1) * 100).toFixed(2)) : null;
  return {
    label: meta.label,
    reference: rule.required,
    close: typeof rule.value === "number" ? rule.value : null,
    distancePct,
  };
}

export function evidenceIssue(code: string) {
  if (deferredEvidence(code)) return "Waiting for broker request capacity.";
  if (code === "not_in_universe") return "This stock is outside the current scan universe.";
  return "Could not check this stock. Retry scheduled.";
}

export function evidenceSentence(row: DiscoveryRow, playbookId: PlaybookId | null): string {
  const pid = playbookId ?? row.primaryPlaybook;
  if (!row.evidence) {
    return row.errorCode ? evidenceIssue(row.errorCode) : "Waiting for completed-bar evidence.";
  }
  if (row.brokerFiltered) return scannerFilterLabel(row.evidence) + ".";
  const ref = referenceLevelInfo(row, pid);
  if (row.status === "matched" && pid && ref && ref.close !== null) {
    const evaluation = row.evidence.analysis.playbooks.find((p) => p.id === pid);
    const volRule = evaluation?.rules.find((r) => r.rule === "break_volume_ratio");
    const volPart =
      volRule && typeof volRule.value === "number"
        ? ` Volume ${volRule.value.toFixed(1)}× average.`
        : "";
    return `Close $${ref.close.toFixed(2)} ${REFERENCE_RULES[pid].verb} at $${ref.reference.toFixed(2)}.${volPart}`;
  }
  if (row.status === "near" && row.nearMiss) {
    return row.nearMiss.missingSummary;
  }
  if (row.status === "missing") return missingEvidenceMessage(row);
  return "Evaluated on completed bars; no active playbook matched.";
}
