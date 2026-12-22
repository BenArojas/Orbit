import type { SectorRotationRow } from "@/types/sectorRotation";
import type { DiscoveryRow } from "@/types/ideasDiscovery";
import type {
  ComparisonCase,
  ComparisonCoverage,
  ComparisonDistanceState,
  ComparisonFact,
  ComparisonIdentity,
  ComparisonInput,
  ComparisonReason,
  RowStamp,
} from "@/types/setupComparison";
import { playbookNames, type PlaybookId } from "../api";
import { BOARD_INTERVAL_MS, compareMatchedRows, liveQuoteExpiry, referenceLevelInfo, setupPlaybook } from "./discoveryRows";

function parseTimeMs(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const parsed = Date.parse(iso);
  return Number.isFinite(parsed) ? parsed : null;
}

function rowExpiryMs(row: DiscoveryRow, stamp: RowStamp): number | null {
  const fromStamp = parseTimeMs(stamp.validUntil);
  const fromEvidence = parseTimeMs(row.evidence?.valid_until);
  return fromStamp !== null && fromEvidence !== null ? Math.min(fromStamp, fromEvidence) : null;
}

function validSession(value: string | null): boolean {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const day = parseTimeMs(value);
  return day !== null && new Date(day).toISOString().slice(0, 10) === value;
}

function rowDailyAsOf(row: DiscoveryRow, stamp: RowStamp): string | null {
  return row.evidence?.daily_as_of ?? stamp.dailyAsOf ?? null;
}

function rowIntradayAsOf(row: DiscoveryRow, stamp: RowStamp): string | null {
  return row.evidence?.intraday_as_of ?? stamp.intradayAsOf ?? null;
}

function rowMatchesPlaybook(row: DiscoveryRow, playbookId: PlaybookId): boolean {
  return row.matchedPlaybooks.some((m) => m.id === playbookId && m.match === true);
}

function needsBroker(row: DiscoveryRow, input: ComparisonInput): boolean {
  const { fromBroker, fromLeaders, fromWatchlists } = row.candidate;
  return input.filters.source === "broker" || (fromBroker && !fromLeaders && !fromWatchlists);
}

function boardExpiry(input: ComparisonInput, nowMs: number): number | null {
  const board = input.board;
  if (!board?.snapshot_id || board.connection_id !== input.connectionId || board.preset_id !== input.filters.preset) return null;
  if (board.state !== "fresh" && board.state !== "partial") return null;
  const source = parseTimeMs(board.source_as_of);
  if (source === null || source > nowMs) return null;
  const expiry = source + 2 * BOARD_INTERVAL_MS;
  return expiry > nowMs ? expiry : null;
}

function verifiedStamp(row: DiscoveryRow, input: ComparisonInput, nowMs: number): RowStamp | null {
  const { conid } = row.candidate;
  const stamp = input.metadataByConid.get(conid);
  if (!stamp?.rulesRevision || stamp.conid !== conid || row.evidence?.conid !== conid) return null;
  if (!input.connectionId || stamp.connectionId !== input.connectionId) return null;
  if (!input.posture || stamp.posture !== input.posture || !validSession(stamp.sessionDate)) return null;
  if (!validSession(stamp.dailyAsOf) || row.evidence.daily_as_of !== stamp.dailyAsOf) return null;
  const checked = parseTimeMs(stamp.checkedAt);
  const expiry = rowExpiryMs(row, stamp);
  if (checked === null || checked > nowMs || expiry === null || expiry <= nowMs) return null;
  return stamp;
}

function validateRow(
  row: DiscoveryRow,
  playbookId: PlaybookId,
  input: ComparisonInput,
  boardConids: ReadonlySet<number>,
  nowMs: number,
): { stamp: RowStamp; dailyAsOf: string; intradayAsOf: string | null } | null {
  if (row.status !== "matched" || !row.evidence || row.errorCode) return null;
  if (!rowMatchesPlaybook(row, playbookId)) return null;
  const stamp = verifiedStamp(row, input, nowMs);
  if (!stamp?.dailyAsOf) return null;
  if (needsBroker(row, input)) {
    if (!stamp.snapshotId || row.evidence.filter_state !== "verified" || !boardConids.has(row.candidate.conid)) return null;
  }
  const intradayAsOf = row.evidence.intraday_as_of;
  if (playbookId === "orb") {
    const cutoff = parseTimeMs(intradayAsOf);
    if (cutoff === null || cutoff > nowMs || stamp.intradayAsOf !== intradayAsOf) return null;
  }
  return { stamp, dailyAsOf: stamp.dailyAsOf, intradayAsOf };
}

function isPeerCompatible(
  base: { stamp: RowStamp; dailyAsOf: string; intradayAsOf: string | null },
  peer: { stamp: RowStamp; dailyAsOf: string; intradayAsOf: string | null },
  playbookId: PlaybookId,
): boolean {
  if (peer.stamp.connectionId !== base.stamp.connectionId) return false;
  if (peer.stamp.sessionDate !== base.stamp.sessionDate) return false;
  if (peer.stamp.rulesRevision !== base.stamp.rulesRevision) return false;
  if (peer.stamp.posture !== base.stamp.posture) return false;
  if (peer.dailyAsOf !== base.dailyAsOf) return false;
  if (playbookId === "orb" && peer.intradayAsOf !== base.intradayAsOf) return false;
  return true;
}

function selectEligiblePeers(
  selectedRow: DiscoveryRow,
  base: { stamp: RowStamp; dailyAsOf: string; intradayAsOf: string | null },
  playbookId: PlaybookId,
  input: ComparisonInput,
  boardConids: ReadonlySet<number>,
  nowMs: number,
): { peers: DiscoveryRow[]; excluded: number } {
  const seen = new Set<number>([selectedRow.candidate.conid]);
  const peers: DiscoveryRow[] = [];
  let excluded = 0;

  for (const candidate of input.rankedVisibleRows) {
    const id = candidate.candidate.conid;
    if (seen.has(id)) continue;
    seen.add(id);
    if (candidate.status !== "matched" || !rowMatchesPlaybook(candidate, playbookId)) continue;
    const valid = validateRow(candidate, playbookId, input, boardConids, nowMs);
    if (!valid || !isPeerCompatible(base, valid, playbookId)) {
      excluded += 1;
      continue;
    }
    if (peers.length < 2) peers.push(candidate);
  }
  return { peers, excluded };
}

function checkFactorAlignment(
  rows: readonly DiscoveryRow[],
  input: ComparisonInput,
  dailyAsOf: string,
  sectorMap: ReadonlyMap<string, SectorRotationRow>,
): { sectorAligned: boolean; rsAligned: boolean; sectorDate: string | null; leaderRevision: string | null } {
  const revisions = new Set<string | null>();
  let sectorAligned = true;
  let hasSectorData = false;
  for (const row of rows) {
    const sec = row.sectorEtf ? sectorMap.get(row.sectorEtf) : undefined;
    if (sec && sec.coverage !== "missing" && Number.isFinite(sec.rs_1w)) {
      hasSectorData = true;
      if (sec.session_date !== dailyAsOf) sectorAligned = false;
    }
    if (Number.isFinite(row.evidence?.rs_percentile ?? row.candidate.rsPercentile)) {
      revisions.add(input.metadataByConid.get(row.candidate.conid)?.leaderRevision ?? null);
    }
  }
  const leaderRevision = revisions.size === 1 ? [...revisions][0] : null;
  const rsAligned = revisions.size === 0 || Boolean(leaderRevision && (!input.leaderRevision || input.leaderRevision === leaderRevision));
  const sectorDate = sectorAligned && hasSectorData ? dailyAsOf : null;
  return { sectorAligned, rsAligned, sectorDate, leaderRevision: rsAligned ? leaderRevision : null };
}

function buildFact(
  row: DiscoveryRow,
  rankIndex: number,
  selectedConid: number,
  playbookId: PlaybookId,
  input: ComparisonInput,
  sectorMap: ReadonlyMap<string, SectorRotationRow>,
  { sectorAligned, rsAligned }: ReturnType<typeof checkFactorAlignment>,
  nowMs: number,
): ComparisonFact {
  const stamp = input.metadataByConid.get(row.candidate.conid)!;
  const sec = row.sectorEtf ? sectorMap.get(row.sectorEtf) : undefined;
  const secAvailable = Boolean(sec && sec.coverage !== "missing" && Number.isFinite(sec.rs_1w) && sec.rs_1w === row.sectorStrength5d);
  const rawRs = row.evidence?.rs_percentile ?? row.candidate.rsPercentile;
  const ref = referenceLevelInfo(row, playbookId);
  const liveFresh = input.connected && liveQuoteExpiry(row, nowMs) !== null && ref?.distancePct != null;
  const isDelayed = input.connected && row.price?.state === "delayed";
  const distanceState: ComparisonDistanceState = liveFresh ? "live" : isDelayed ? "delayed" : "unavailable";
  return {
    conid: row.candidate.conid,
    symbol: row.candidate.symbol,
    selected: row.candidate.conid === selectedConid,
    rankedFirst: rankIndex === 0,
    rankInCompared: rankIndex + 1,
    sectorEtf: row.sectorEtf,
    sectorStrength5d: sectorAligned && secAvailable ? sec!.rs_1w : null,
    sectorDate: secAvailable ? (sec!.session_date ?? null) : null,
    rsPercentile: rsAligned && Number.isFinite(rawRs) ? rawRs : null,
    referenceLabel: ref?.label ?? null,
    referencePrice: ref?.reference ?? null,
    distancePct: liveFresh ? ref.distancePct : null,
    distanceState,
    priceReceivedAt: liveFresh ? (row.price?.received_at ?? null) : null,
    playbookResult: "Pass",
    dailyAsOf: rowDailyAsOf(row, stamp),
    intradayAsOf: rowIntradayAsOf(row, stamp),
  };
}

function buildCounterpoint(
  reason: ComparisonReason,
  facts: readonly ComparisonFact[],
  rsAligned: boolean,
): string | null {
  if (!rsAligned || facts.length < 2) return null;
  const leader = facts[0];
  const others = facts.slice(1);
  if (reason === "sector_strength" || reason === "sector_mapping") {
    const withRs = others
      .filter((f) => typeof f.rsPercentile === "number")
      .sort((a, b) => (b.rsPercentile as number) - (a.rsPercentile as number));
    const best = withRs[0];
    if (!best) return null;
    if (typeof leader.rsPercentile === "number" && (best.rsPercentile as number) > leader.rsPercentile) {
      const prefix = best.selected ? `Selected ${best.symbol}` : best.symbol;
      return `${prefix} has higher published RS (${best.rsPercentile} vs ${leader.rsPercentile}).`;
    }
    if (leader.rsPercentile === null) {
      const prefix = best.selected ? `Selected ${best.symbol}` : best.symbol;
      return `${prefix} has published RS (${best.rsPercentile}), while ${leader.symbol} has no published RS.`;
    }
  }
  return null;
}

function buildNarrative(
  orderedRows: readonly DiscoveryRow[],
  facts: readonly ComparisonFact[],
  selectedRow: DiscoveryRow,
  rsAligned: boolean,
) {
  const [leader] = orderedRows;
  const first = leader.candidate.conid === selectedRow.candidate.conid;
  const target = first ? orderedRows[1] : selectedRow;
  const { reason } = compareMatchedRows(leader, target);
  const other = facts.find(f => f.conid === target.candidate.conid)!;
  const pair = facts[0].symbol + " and " + other.symbol;
  const counterpoint = buildCounterpoint(reason, facts, rsAligned);
  const hasSector = facts[0].sectorStrength5d !== null && other.sectorStrength5d !== null;
  const hasRs = facts[0].rsPercentile !== null && other.rsPercentile !== null;
  if (reason === "sector_mapping") {
    return { reason, counterpoint, headline: facts[0].symbol + " sorts ahead because " + other.symbol + " lacks a sector mapping.",
      whyFirst: "Orbit lists mapped sectors first. A gap in coverage gives no trading advantage." };
  }
  const sectorWins = reason === "sector_strength" && hasSector;
  const rsWins = reason === "rs_percentile" && hasRs;
  if (sectorWins || rsWins) {
    const lead = first ? " leads this compared set" : " ranks ahead of selected " + other.symbol;
    const headline = facts[0].symbol + lead + (sectorWins ? " on 5D sector strength." : " on published RS.");
    const whyFirst = sectorWins
      ? "Orbit sorts by 5-session sector excess vs SPY before published RS."
      : hasSector ? pair + " have equal sector excess. Published RS decides their order."
      : "Sector excess is unavailable for this comparison. Published RS decides their order.";
    return { reason, headline, counterpoint, whyFirst: whyFirst + " Rank does not predict win probability." };
  }
  if (!hasSector || !hasRs) {
    const factor = reason === "rs_percentile" || hasSector ? "Published RS" : "Sector excess";
    return { reason, counterpoint, headline: factor + " is unavailable for a direct comparison of " + pair + ".",
      whyFirst: "The shortlist keeps its order. Incomplete evidence cannot establish a lead or a tie." };
  }
  return { reason, counterpoint, headline: pair + " tie on sector excess and published RS.",
    whyFirst: "Orbit uses the symbol or contract ID to order equal results." };
}

function collectLimitations(
  facts: readonly ComparisonFact[],
  sectorAligned: boolean,
  rsAligned: boolean,
  excludedPeers: number,
): string[] {
  const limits: string[] = [];
  if (facts.some((f) => f.distanceState === "delayed")) {
    limits.push("Delayed quotes are excluded from live distance comparisons.");
  }
  if (!sectorAligned) {
    limits.push("Sector dates are not aligned with completed bars; sector excess comparison is omitted.");
  } else {
    const noSector = facts.filter((f) => f.sectorStrength5d === null).map((f) => f.symbol);
    if (noSector.length > 0) limits.push(`Sector excess unavailable for ${noSector.join(", ")}.`);
  }
  if (!rsAligned) {
    limits.push("Published RS revisions differ or are missing. RS comparison is unavailable.");
  } else {
    const noRs = facts.filter((f) => f.rsPercentile === null).map((f) => f.symbol);
    if (noRs.length > 0) limits.push(`Published RS unavailable for ${noRs.join(", ")}.`);
  }
  if (excludedPeers > 0) {
    const noun = excludedPeers === 1 ? "peer was" : "peers were";
    limits.push(`${excludedPeers} matched ${noun} excluded due to incompatible dates, rules, or freshness.`);
  }
  return limits;
}

function computeExpiresAtMs(rows: readonly DiscoveryRow[], input: ComparisonInput, nowMs: number): number | null {
  let earliest: number | null = null;
  for (const row of rows) {
    const stamp = input.metadataByConid.get(row.candidate.conid);
    const evExp = stamp ? rowExpiryMs(row, stamp) : null;
    const qExp = liveQuoteExpiry(row, nowMs);
    const membership = needsBroker(row, input) ? boardExpiry(input, nowMs) : null;
    for (const candidate of [evExp, qExp, membership]) {
      if (candidate !== null && (earliest === null || candidate < earliest)) earliest = candidate;
    }
  }
  return earliest;
}

function buildFingerprint(
  input: ComparisonInput,
  playbookId: PlaybookId | null,
  selectedConid: number | null,
  peerConids: readonly number[],
  reason: ComparisonReason | null,
  facts: readonly ComparisonFact[],
  rows: readonly DiscoveryRow[],
): string {
  return JSON.stringify({
    conn: input.connectionId,
    connected: input.connected,
    pb: playbookId,
    source: input.filters.source,
    preset: input.filters.preset,
    hygiene: Object.entries(input.filters.hygiene).sort(),
    sector: input.filters.sector,
    pbFilter: input.filters.playbook,
    bucket: input.filters.bucket,
    posture: input.posture,
    selected: selectedConid,
    peers: peerConids,
    reason,
    rows: facts.map((f, index) => {
      const st = input.metadataByConid.get(f.conid);
      return [
        f.conid, f.symbol, st?.rulesRevision, st?.sessionDate,
        rows[index].matchedPlaybooks.find(pb => pb.id === playbookId)?.rules,
        needsBroker(rows[index], input),
        f.dailyAsOf, f.intradayAsOf, st?.leaderRevision,
        f.sectorEtf, f.sectorStrength5d, f.sectorDate, f.rsPercentile, f.referencePrice,
      ];
    }),
  });
}

function limitedCase(
  input: ComparisonInput,
  playbookId: PlaybookId | null,
  headline: string,
  limitations: string[],
  selectedRow: DiscoveryRow | null,
  excludedPeers = 0,
): ComparisonCase {
  const stamp = selectedRow ? input.metadataByConid.get(selectedRow.candidate.conid) : undefined;
  const coverage: ComparisonCoverage = {
    selectedEligible: false,
    eligiblePeers: 0,
    excludedPeers,
    dailyAsOf: selectedRow && stamp ? rowDailyAsOf(selectedRow, stamp) : selectedRow?.evidence?.daily_as_of ?? null,
    intradayAsOf: selectedRow && stamp ? rowIntradayAsOf(selectedRow, stamp) : selectedRow?.evidence?.intraday_as_of ?? null,
    sectorDate: null,
    leaderRevision: stamp?.leaderRevision ?? input.leaderRevision,
    hasSectorData: false,
    hasRsData: false,
    hasLiveDistance: false,
    hasDelayedQuotes: false,
    sourceScope: input.filters.source,
  };
  return {
    status: "limited",
    playbookId,
    playbookName: playbookId ? playbookNames[playbookId] : null,
    selected: null,
    peers: [],
    facts: [],
    decidingReason: null,
    headline, counterpoint: null, whyFirst: null,
    limitations,
    coverage,
    fingerprint: buildFingerprint(input, playbookId, selectedRow?.candidate.conid ?? null, [], null, [], []),
    expiresAtMs: null,
  };
}

function nonMatchedReason(row: DiscoveryRow, noLongerMatches: boolean): { headline: string; limitation: string } {
  const sym = row.candidate.symbol;
  if (row.brokerFiltered) {
    return { headline: `${sym} is outside your scanner filters.`, limitation: "Comparison requires a verified match." };
  }
  if (noLongerMatches) {
    return {
      headline: `${sym} no longer matches the current filter.`,
      limitation: "Comparative conclusions require a currently matched setup.",
    };
  }
  if (row.status === "near") {
    return {
      headline: `${sym} is a near miss, not a confirmed match.`,
      limitation: "Comparison is limited to confirmed playbook matches.",
    };
  }
  if (row.status === "pending") {
    return {
      headline: `Checking completed-bar evidence for ${sym}.`,
      limitation: "Comparison becomes available once evidence loads.",
    };
  }
  if (row.status === "missing" || row.errorCode) {
    return {
      headline: `Evidence for ${sym} is incomplete.`,
      limitation: "Comparison requires verified completed-bar evidence.",
    };
  }
  return {
    headline: `${sym} did not match an active playbook.`,
    limitation: "Comparison is limited to confirmed playbook matches.",
  };
}

function buildCoverage(
  facts: readonly ComparisonFact[],
  peerCount: number,
  excluded: number,
  base: { dailyAsOf: string; intradayAsOf: string | null },
  sectorDate: string | null,
  leaderRevision: string | null,
  sourceScope: ComparisonInput["filters"]["source"],
): ComparisonCoverage {
  return {
    selectedEligible: true,
    eligiblePeers: peerCount,
    excludedPeers: excluded,
    dailyAsOf: base.dailyAsOf,
    intradayAsOf: base.intradayAsOf,
    sectorDate,
    leaderRevision,
    hasSectorData: facts.some((f) => f.sectorStrength5d !== null),
    hasRsData: facts.some((f) => f.rsPercentile !== null),
    hasLiveDistance: facts.some((f) => f.distanceState === "live"),
    hasDelayedQuotes: facts.some((f) => f.distanceState === "delayed"),
    sourceScope,
  };
}

function toIdentities(facts: readonly ComparisonFact[], playbookId: PlaybookId): ComparisonIdentity[] {
  return facts.map((f) => ({
    conid: f.conid,
    symbol: f.symbol,
    playbookId,
    selected: f.selected,
    rankedFirst: f.rankedFirst,
    rankInCompared: f.rankInCompared,
  }));
}

function buildVerifiedCase(
  input: ComparisonInput,
  selectedRow: DiscoveryRow,
  base: { stamp: RowStamp; dailyAsOf: string; intradayAsOf: string | null },
  playbookId: PlaybookId,
  boardConids: ReadonlySet<number>,
  nowMs: number,
): ComparisonCase {
  const { peers: peerRows, excluded } = selectEligiblePeers(selectedRow, base, playbookId, input, boardConids, nowMs);
  const sectorMap = new Map(input.sectors.map((s) => [s.symbol, s]));
  const orderedRows = [selectedRow, ...peerRows].sort((a, b) => compareMatchedRows(a, b).order);
  const alignment = checkFactorAlignment(orderedRows, input, base.dailyAsOf, sectorMap);
  const facts = orderedRows.map((row, idx) =>
    buildFact(row, idx, selectedRow.candidate.conid, playbookId, input, sectorMap, alignment, nowMs),
  );
  const identities = toIdentities(facts, playbookId);
  const selected = identities.find((i) => i.selected) ?? null;
  const peers = identities.filter((i) => !i.selected);
  const limitations = collectLimitations(facts, alignment.sectorAligned, alignment.rsAligned, excluded);
  const coverage = buildCoverage(
    facts, peers.length, excluded, base, alignment.sectorDate, alignment.leaderRevision, input.filters.source,
  );
  const expiresAtMs = computeExpiresAtMs(orderedRows, input, nowMs);

  const narrative = peers.length ? buildNarrative(orderedRows, facts, selectedRow, alignment.rsAligned) : null;
  if (!narrative && !excluded) {
    limitations.unshift("No other matched setups share this playbook and evidence window in the current filter.");
  }
  const decidingReason = narrative?.reason ?? null;
  const fingerprint = buildFingerprint(
    input, playbookId, selectedRow.candidate.conid, peers.map(p => p.conid), decidingReason, facts, orderedRows,
  );
  return {
    status: narrative ? "current" : "limited", playbookId, playbookName: playbookNames[playbookId],
    selected, peers, facts, decidingReason, limitations, coverage, fingerprint, expiresAtMs,
    headline: narrative?.headline ?? selectedRow.candidate.symbol + " matches " + playbookNames[playbookId] + " with no comparable peers here.",
    counterpoint: narrative?.counterpoint ?? null, whyFirst: narrative?.whyFirst ?? null,
  };
}

export function buildComparison(input: ComparisonInput, nowMs: number): ComparisonCase {
  const selectedRow = input.selectedRow;
  if (!selectedRow) {
    return limitedCase(input, null, "Select a matched setup to inspect local evidence.", [], null);
  }
  if (input.selection.noLongerMatches || selectedRow.status !== "matched") {
    const msg = nonMatchedReason(selectedRow, input.selection.noLongerMatches);
    return limitedCase(input, selectedRow.primaryPlaybook, msg.headline, [msg.limitation], selectedRow);
  }
  const playbookId = setupPlaybook(selectedRow, input.selection);
  if (!playbookId || !input.activePlaybooks.includes(playbookId) || !rowMatchesPlaybook(selectedRow, playbookId)) {
    return limitedCase(
      input, playbookId, `${selectedRow.candidate.symbol} has no active matched playbook selected.`,
      ["Choose an active matched playbook to compare peers."], selectedRow,
    );
  }
  if (!input.connected || !input.connectionId) {
    return limitedCase(input, playbookId, "Disconnected. Comparison paused.", ["Disconnected. Reconnect to verify these setups."], selectedRow);
  }
  if (input.selection.selectedConid !== selectedRow.candidate.conid ||
      !input.rankedVisibleRows.some(row => row.candidate.conid === selectedRow.candidate.conid)) {
    return limitedCase(input, playbookId, "Selection outside the current shortlist.", [], selectedRow);
  }
  const boardRows = boardExpiry(input, nowMs) === null ? [] : input.board?.rows ?? [];
  const boardConids = new Set(boardRows.map(r => r.conid));
  const base = validateRow(selectedRow, playbookId, input, boardConids, nowMs);
  if (!base) {
    return limitedCase(
      input, playbookId, `${selectedRow.candidate.symbol} evidence cannot be verified for comparison.`,
      ["Evidence provenance is missing, expired, or outside the active board scope."], selectedRow,
    );
  }
  return buildVerifiedCase(input, selectedRow, base, playbookId, boardConids, nowMs);
}
