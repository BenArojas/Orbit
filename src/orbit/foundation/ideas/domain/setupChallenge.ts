import type { AgentStatus, ProviderId } from "@/types/agent";
import type { DiscoveryRow, DiscoveryState } from "@/types/ideasDiscovery";
import type { ComparisonState } from "@/types/setupComparison";
import type {
  AbstainReason,
  CandidateAlias,
  ChallengeAvailability,
  ChallengeBinding,
  ChallengeCandidateBinding,
  ChallengeHighlight,
  ChallengeLimitation,
  ChallengeRequest,
  ChallengeState,
  ChallengeUnavailableCode,
  LimitationCode,
  ObjectionCode,
  PeerAlias,
  RecheckCode,
  VerifiedChallengeView,
} from "@/types/setupChallenge";

import { BOARD_INTERVAL_MS } from "./discoveryRows";

const VALID_PROVIDERS = new Set<ProviderId>(["openai", "openrouter", "vercel"]);
const MODEL_RE = /^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,119}$/;
const ID_RE = /^[A-Za-z0-9._:-]{1,128}$/;
const ROW_REF_RE = /^ev_[A-Za-z0-9_-]{22,86}$/;
const SECTOR_REF_RE = /^sr_[A-Za-z0-9_-]{22,86}$/;

const UNAVAILABLE_CODES = new Set<ChallengeUnavailableCode>([
  "disabled",
  "unsupported_route",
  "evidence_unavailable",
  "key_unavailable",
  "timeout",
  "provider_error",
  "invalid_response",
]);

const LIMITATION_CODES = new Set<LimitationCode>([
  "sector_strip_omitted",
  "sector_mapping_missing",
  "sector_observation_missing",
  "rs_snapshot_unavailable",
  "rs_value_missing",
]);

const EXPECTED_RECHECK: Record<ObjectionCode, RecheckCode> = {
  peer_rs_stronger: "recheck_next_published_rs_update",
  peer_sector_stronger: "recheck_next_completed_sector_session",
};

const FINDING_KEYS = [
  "objection_code",
  "selected_alias",
  "peer_alias",
  "supporting_fact_ids",
  "counterpoint_fact_id",
  "recheck_code",
  "limitations",
] as const;

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function hasExactKeys(obj: Record<string, unknown>, allowed: readonly string[]): boolean {
  const keys = Object.keys(obj);
  return keys.length === allowed.length && allowed.every((k) => Object.prototype.hasOwnProperty.call(obj, k));
}

function hasAllowedKeys(obj: Record<string, unknown>, allowed: readonly string[]): boolean {
  const set = new Set(allowed);
  return Object.keys(obj).every((k) => set.has(k));
}

function parseTimeMs(iso: string | null | undefined): number | null {
  if (!iso || typeof iso !== "string") return null;
  const match = /^(\d{4}-\d{2}-\d{2})T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/.exec(iso);
  if (!match) return null;
  const day = Date.parse(match[1]);
  if (!Number.isFinite(day) || new Date(day).toISOString().slice(0, 10) !== match[1]) return null;
  const parsed = Date.parse(iso);
  return Number.isFinite(parsed) ? parsed : null;
}

function isFiniteNum(value: number | null | undefined): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function needsBrokerMembership(row: DiscoveryRow, source: DiscoveryState["filters"]["source"]): boolean {
  const { fromBroker, fromLeaders, fromWatchlists } = row.candidate;
  return source === "broker" || (fromBroker && !fromLeaders && !fromWatchlists);
}

export function challengeAvailability(status: AgentStatus | undefined | null): ChallengeAvailability | null {
  if (!status || status.comparison_challenge_available !== true) return null;
  const provider = status.settings?.connection?.provider;
  if (!provider || !VALID_PROVIDERS.has(provider)) return null;
  if (status.credential !== "configured" || status.credentials?.[provider] !== "configured") return null;
  const readiness = status.readiness;
  if (!readiness || !["available", "retiring"].includes(readiness.state)) return null;
  const model = readiness.effective_model;
  if (typeof model !== "string" || !MODEL_RE.test(model)) return null;
  const saved = status.settings.connection.model;
  if (saved !== null && saved !== model) return null;
  return { provider, model, capabilityKey: `${provider}:${model}` };
}

function resolveCandidateBinding(
  alias: CandidateAlias,
  conid: number,
  discovery: DiscoveryState,
  comparison: ComparisonState,
  nowMs: number,
): ChallengeCandidateBinding | null {
  const row = discovery.rankedVisibleRows.find((r) => r.candidate.conid === conid);
  const fact = comparison.activeCase.facts.find((f) => f.conid === conid);
  const stamp = discovery.metadataByConid.get(conid);
  if (!row || !fact || !stamp || !row.evidence || row.evidence.conid !== conid) return null;
  if (stamp.conid !== conid || stamp.connectionId !== discovery.connectionId) return null;
  if (row.status !== "matched" || row.errorCode || row.candidate.symbol !== fact.symbol) return null;
  if (!row.matchedPlaybooks.some(pb => pb.id === comparison.activeCase.playbookId && pb.match === true)) return null;
  const ref = row.evidence.evidence_ref;
  if (typeof ref !== "string" || !ROW_REF_RE.test(ref)) return null;
  const stampExp = parseTimeMs(stamp.validUntil);
  const evExp = parseTimeMs(row.evidence.valid_until);
  if (stampExp === null || evExp === null || Math.min(stampExp, evExp) <= nowMs) return null;
  return {
    alias,
    conid,
    symbol: fact.symbol,
    evidenceRef: ref,
    validUntilMs: Math.min(stampExp, evExp),
    sectorEtf: fact.sectorEtf,
    sectorStrength5d: fact.sectorStrength5d,
    rsPercentile: fact.rsPercentile,
    needsBroker: needsBrokerMembership(row, discovery.filters.source),
  };
}

function resolveSectorRef(
  candidates: readonly ChallengeCandidateBinding[],
  discovery: DiscoveryState,
  hasSectorData: boolean,
): { ok: boolean; sectorRef: string | null } {
  if (!hasSectorData) return { ok: true, sectorRef: null };
  const sectorMap = new Map(discovery.sectors.map((s) => [s.symbol, s]));
  const refs = new Set<string>();
  for (const cand of candidates) {
    if (!isFiniteNum(cand.sectorStrength5d) || !cand.sectorEtf) continue;
    const observation = sectorMap.get(cand.sectorEtf);
    if (observation?.rs_1w !== cand.sectorStrength5d || observation.coverage === "missing") {
      return { ok: false, sectorRef: null };
    }
    const ref = observation.sector_ref;
    if (typeof ref !== "string" || !SECTOR_REF_RE.test(ref)) return { ok: false, sectorRef: null };
    refs.add(ref);
  }
  return refs.size === 1 ? { ok: true, sectorRef: [...refs][0] } : { ok: false, sectorRef: null };
}

function resolveBoardSnapshotId(
  candidates: readonly ChallengeCandidateBinding[],
  discovery: DiscoveryState,
): { ok: boolean; snapshotId: string | null; requiresBoard: boolean } {
  const requiresBoard = candidates.some((c) => c.needsBroker);
  if (!requiresBoard) return { ok: true, snapshotId: null, requiresBoard: false };
  const board = discovery.board;
  if (!board?.snapshot_id || !ID_RE.test(board.snapshot_id)) return { ok: false, snapshotId: null, requiresBoard };
  if (board.connection_id !== discovery.connectionId || board.preset_id !== discovery.filters.preset) {
    return { ok: false, snapshotId: null, requiresBoard };
  }
  if (board.state !== "fresh" && board.state !== "partial") return { ok: false, snapshotId: null, requiresBoard };
  const symbols = new Map(board.rows.slice(0, discovery.filters.hygiene.limit).map(r => [r.conid, r.symbol]));
  for (const cand of candidates) {
    if (!cand.needsBroker) continue;
    const row = discovery.rankedVisibleRows.find((r) => r.candidate.conid === cand.conid);
    if (symbols.get(cand.conid) !== cand.symbol || row?.evidence?.filter_state !== "verified") {
      return { ok: false, snapshotId: null, requiresBoard };
    }
  }
  return { ok: true, snapshotId: board.snapshot_id, requiresBoard };
}

function hasComparableFactor(candidates: readonly ChallengeCandidateBinding[], sectorRef: string | null): boolean {
  const [selected, ...peers] = candidates;
  if (!selected || peers.length === 0) return false;
  const sectorOk = sectorRef !== null && isFiniteNum(selected.sectorStrength5d) && peers.some((p) => isFiniteNum(p.sectorStrength5d));
  const rsOk = isFiniteNum(selected.rsPercentile) && peers.some((p) => isFiniteNum(p.rsPercentile));
  return sectorOk || rsOk;
}

function bindCandidates(
  discovery: DiscoveryState, comparison: ComparisonState, nowMs: number,
): ChallengeCandidateBinding[] | null {
  const { activeCase } = comparison;
  if (!activeCase.selected) return null;
  const aliases: CandidateAlias[] = ["A", "B", "C"];
  const orderedIds = [activeCase.selected.conid, ...activeCase.peers.map((p) => p.conid)];
  if (new Set(orderedIds).size !== orderedIds.length) return null;

  const candidates: ChallengeCandidateBinding[] = [];
  for (let i = 0; i < orderedIds.length; i += 1) {
    const bound = resolveCandidateBinding(aliases[i], orderedIds[i], discovery, comparison, nowMs);
    if (!bound) return null;
    candidates.push(bound);
  }
  if (new Set(candidates.map((c) => c.evidenceRef)).size !== candidates.length) return null;
  return candidates;
}

function bindingDeadline(
  candidates: readonly ChallengeCandidateBinding[], discovery: DiscoveryState, requiresBoard: boolean, nowMs: number,
): number | null {
  const deadlines = candidates.map(c => c.validUntilMs);
  if (requiresBoard) {
    const observed = parseTimeMs(discovery.board?.source_as_of);
    if (observed === null || observed > nowMs) return null;
    deadlines.push(observed + 2 * BOARD_INTERVAL_MS);
  }
  return Math.min(...deadlines);
}

export function bindChallenge(
  discovery: DiscoveryState,
  comparison: ComparisonState,
  availability: ChallengeAvailability | null,
  nowMs = Date.now(),
): ChallengeBinding | null {
  if (!availability || !comparison.expanded || comparison.status !== "current") return null;
  const { activeCase } = comparison;
  if (activeCase.status !== "current" || !activeCase.playbookId || !activeCase.selected) return null;
  if (activeCase.peers.length < 1 || activeCase.peers.length > 2) return null;
  if (!discovery.connected || !discovery.connectionId || !ID_RE.test(discovery.connectionId)) return null;
  if (discovery.selection.selectedConid !== activeCase.selected.conid || discovery.selection.noLongerMatches) return null;

  const candidates = bindCandidates(discovery, comparison, nowMs);
  if (!candidates) return null;
  const sec = resolveSectorRef(candidates, discovery, activeCase.coverage.hasSectorData);
  const board = resolveBoardSnapshotId(candidates, discovery);
  if (!sec.ok || !board.ok || !hasComparableFactor(candidates, sec.sectorRef)) return null;

  const expiresAtMs = bindingDeadline(candidates, discovery, board.requiresBoard, nowMs);
  if (expiresAtMs === null || expiresAtMs <= nowMs) return null;
  return {
    fingerprint: activeCase.fingerprint,
    connectionId: discovery.connectionId,
    provider: availability.provider,
    model: availability.model,
    capabilityKey: availability.capabilityKey,
    playbookId: activeCase.playbookId,
    source: discovery.filters.source,
    selectedRef: candidates[0].evidenceRef,
    peerRefs: candidates.slice(1).map((c) => c.evidenceRef),
    sectorRef: sec.sectorRef,
    snapshotId: board.snapshotId,
    orderedConids: candidates.map(c => c.conid),
    candidates,
    requiresBoardMembership: board.requiresBoard,
    expiresAtMs,
  };
}

export function toChallengeRequest(binding: ChallengeBinding, requestId: string): ChallengeRequest {
  return {
    selection: {
      connection_id: binding.connectionId,
      selected_ref: binding.selectedRef,
      peer_refs: [...binding.peerRefs],
      sector_ref: binding.sectorRef,
      snapshot_id: binding.snapshotId,
      source: binding.source,
      playbook_id: binding.playbookId,
    },
    expected_provider: binding.provider,
    expected_model: binding.model,
    request_id: requestId,
  };
}

function invalidReply(): ChallengeState {
  return {
    kind: "unavailable",
    code: "invalid_response",
    title: "Challenge unavailable",
    detail: "Couldn’t verify this review. The local comparison is still available.",
  };
}

function unavailableCopy(code: ChallengeUnavailableCode): { title: string; detail: string } {
  switch (code) {
    case "disabled":
      return { title: "Local comparison", detail: "Agent challenges are currently disabled." };
    case "timeout":
      return { title: "Challenge timed out", detail: "The review took too long. Local comparison evidence remains available." };
    case "unsupported_route":
      return { title: "Challenge unavailable", detail: "This model is unavailable for setup challenges." };
    case "evidence_unavailable":
      return { title: "Evidence unavailable", detail: "Verified comparison evidence expired or is no longer available." };
    case "key_unavailable":
      return { title: "Credential unavailable", detail: "The configured provider credential could not be used." };
    case "provider_error":
      return { title: "Challenge unavailable", detail: "The review could not be completed. Local comparison evidence remains available." };
    case "invalid_response":
      return { title: "Challenge unavailable", detail: "Couldn’t verify this review. The local comparison is still available." };
  }
}

function parseLimitations(raw: unknown, validAliases: ReadonlySet<CandidateAlias>): ChallengeLimitation[] | null {
  if (!Array.isArray(raw) || raw.length > 2 * validAliases.size) return null;
  const parsed: ChallengeLimitation[] = [];
  for (const item of raw) {
    if (!isPlainObject(item) || !hasAllowedKeys(item, ["code", "alias"])) return null;
    if (typeof item.code !== "string" || !LIMITATION_CODES.has(item.code as LimitationCode)) return null;
    const alias = item.alias === undefined ? null : item.alias;
    if (alias !== null && (typeof alias !== "string" || !validAliases.has(alias as CandidateAlias))) return null;
    const global = item.code === "sector_strip_omitted" || item.code === "rs_snapshot_unavailable";
    if (global !== (alias === null)) return null;
    if (parsed.some(l => l.code === item.code && l.alias === alias)) return null;
    parsed.push({ code: item.code as LimitationCode, alias: alias as CandidateAlias | null });
  }
  return parsed;
}

function formatLimitation(lim: ChallengeLimitation, binding: ChallengeBinding): string {
  const sym = lim.alias ? binding.candidates.find((c) => c.alias === lim.alias)?.symbol ?? lim.alias : null;
  switch (lim.code) {
    case "sector_strip_omitted":
      return "Sector strip omitted from this review.";
    case "sector_mapping_missing":
      return sym ? `Sector mapping unavailable for ${sym}.` : "Sector mapping unavailable.";
    case "sector_observation_missing":
      return sym ? `Sector excess unavailable for ${sym}.` : "Sector excess unavailable.";
    case "rs_snapshot_unavailable":
      return "Published RS snapshot unavailable.";
    case "rs_value_missing":
      return sym ? `Published RS unavailable for ${sym}.` : "Published RS unavailable.";
  }
}

function hasContradictingLimitation(
  lims: readonly ChallengeLimitation[],
  factor: "sector" | "rs",
  peerAlias: PeerAlias,
): boolean {
  const involved = new Set<CandidateAlias>(["A", peerAlias]);
  return lims.some((lim) => {
    if (factor === "sector") {
      if (lim.code === "sector_strip_omitted") return true;
      return (lim.code === "sector_mapping_missing" || lim.code === "sector_observation_missing") &&
        (lim.alias === null || involved.has(lim.alias));
    }
    if (lim.code === "rs_snapshot_unavailable") return true;
    return lim.code === "rs_value_missing" && (lim.alias === null || involved.has(lim.alias));
  });
}

function formatSignedPp(value: number, decimals = 1): string {
  const rounded = Number(value.toFixed(decimals));
  const safe = Object.is(rounded, -0) ? 0 : rounded;
  return `${safe > 0 ? "+" : ""}${safe.toFixed(decimals)} pp`;
}

function formatPpPair(higher: number, lower: number): string {
  const a1 = formatSignedPp(higher, 1);
  const b1 = formatSignedPp(lower, 1);
  if (a1 !== b1) return `${a1} vs ${b1}`;
  const a2 = formatSignedPp(higher, 2);
  const b2 = formatSignedPp(lower, 2);
  if (a2 !== b2) return `${a2} vs ${b2}`;
  return "A lead of less than 0.1 pp";
}

function formatPpLead(diff: number): string {
  return diff < 0.1 - 1e-10 ? "less than 0.1 pp" : `${diff.toFixed(1)} pp`;
}

function formatRsPair(higher: number, lower: number): string {
  const bothInt = Number.isInteger(higher) && Number.isInteger(lower);
  const a0 = bothInt ? String(higher) : higher.toFixed(1);
  const b0 = bothInt ? String(lower) : lower.toFixed(1);
  if (a0 !== b0) return `${a0} vs ${b0}`;
  const a2 = higher.toFixed(2);
  const b2 = lower.toFixed(2);
  return a2 !== b2 ? `${a2} vs ${b2}` : "A lead of less than 0.01";
}

function buildRsReviewedView(
  requestId: string,
  selected: ChallengeCandidateBinding,
  peer: ChallengeCandidateBinding,
  hasCounterpoint: boolean,
  limitations: string[],
  validUntilMs: number,
): VerifiedChallengeView {
  const highlights: ChallengeHighlight[] = [
    { conid: peer.conid, factor: "rs", tone: "objection", label: "Peer advantage in Agent challenge" },
  ];
  let counterpointText: string | null = null;
  if (hasCounterpoint && isFiniteNum(selected.sectorStrength5d) && isFiniteNum(peer.sectorStrength5d)) {
    const lead = formatPpLead(selected.sectorStrength5d - peer.sectorStrength5d);
    counterpointText = `${selected.symbol}’s sector leads by ${lead} over five sessions.`;
    highlights.push({
      conid: selected.conid,
      factor: "sector",
      tone: "counterpoint",
      label: "Selected stock counterpoint in Agent challenge",
    });
  }
  return {
    requestId,
    objectionCode: "peer_rs_stronger",
    selectedConid: selected.conid,
    selectedSymbol: selected.symbol,
    peerConid: peer.conid,
    peerSymbol: peer.symbol,
    title: `${peer.symbol} has stronger stock RS`,
    leadText: formatRsPair(peer.rsPercentile!, selected.rsPercentile!),
    detailText: "on published RS.",
    counterpointText,
    recheckText: `Does ${peer.symbol} still lead when RS updates?`,
    limitations,
    highlights,
    validUntilMs,
  };
}

function buildSectorReviewedView(
  requestId: string,
  selected: ChallengeCandidateBinding,
  peer: ChallengeCandidateBinding,
  hasCounterpoint: boolean,
  limitations: string[],
  validUntilMs: number,
): VerifiedChallengeView {
  const highlights: ChallengeHighlight[] = [
    { conid: peer.conid, factor: "sector", tone: "objection", label: "Peer advantage in Agent challenge" },
  ];
  let counterpointText: string | null = null;
  if (hasCounterpoint && isFiniteNum(selected.rsPercentile) && isFiniteNum(peer.rsPercentile)) {
    counterpointText = `${selected.symbol} leads on published RS (${formatRsPair(selected.rsPercentile, peer.rsPercentile)}).`;
    highlights.push({
      conid: selected.conid,
      factor: "rs",
      tone: "counterpoint",
      label: "Selected stock counterpoint in Agent challenge",
    });
  }
  return {
    requestId,
    objectionCode: "peer_sector_stronger",
    selectedConid: selected.conid,
    selectedSymbol: selected.symbol,
    peerConid: peer.conid,
    peerSymbol: peer.symbol,
    title: `${peer.symbol} has stronger 5D sector excess`,
    leadText: formatPpPair(peer.sectorStrength5d!, selected.sectorStrength5d!),
    detailText: "over five sessions.",
    counterpointText,
    recheckText: `Does ${peer.symbol}’s sector still lead after the next completed session?`,
    limitations,
    highlights,
    validUntilMs,
  };
}

function validateFactorDirection(
  factor: "sector" | "rs",
  higher: ChallengeCandidateBinding,
  lower: ChallengeCandidateBinding,
  sectorRef: string | null,
  lims: readonly ChallengeLimitation[],
  peerAlias: PeerAlias,
): boolean {
  if (hasContradictingLimitation(lims, factor, peerAlias)) return false;
  if (factor === "rs") {
    return isFiniteNum(higher.rsPercentile) && isFiniteNum(lower.rsPercentile) && higher.rsPercentile > lower.rsPercentile;
  }
  return (
    sectorRef !== null &&
    isFiniteNum(higher.sectorStrength5d) &&
    isFiniteNum(lower.sectorStrength5d) &&
    higher.sectorStrength5d > lower.sectorStrength5d
  );
}

function verifiedLimitations(
  finding: Record<string, unknown>, binding: ChallengeBinding, objection: ObjectionCode,
  selected: ChallengeCandidateBinding, peer: ChallengeCandidateBinding, peerAlias: PeerAlias,
): ChallengeLimitation[] | null {
  const expectedSupport = objection === "peer_rs_stronger" ? `rs_greater:${peerAlias}:A` : `sector_excess_greater:${peerAlias}:A`;
  if (!Array.isArray(finding.supporting_fact_ids) || finding.supporting_fact_ids.length !== 1 || finding.supporting_fact_ids[0] !== expectedSupport) {
    return null;
  }
  const lims = parseLimitations(finding.limitations, new Set(binding.candidates.map((c) => c.alias)));
  if (!lims) return null;

  const objFactor = objection === "peer_rs_stronger" ? "rs" : "sector";
  if (!validateFactorDirection(objFactor, peer, selected, binding.sectorRef, lims, peerAlias)) return null;

  const cpId = finding.counterpoint_fact_id;
  if (cpId !== null) {
    const expectedCp = objection === "peer_rs_stronger" ? `sector_excess_greater:A:${peerAlias}` : `rs_greater:A:${peerAlias}`;
    const cpFactor = objection === "peer_rs_stronger" ? "sector" : "rs";
    if (cpId !== expectedCp || !validateFactorDirection(cpFactor, selected, peer, binding.sectorRef, lims, peerAlias)) {
      return null;
    }
  }
  return lims;
}

function verifyReviewedFinding(
  rawReply: Record<string, unknown>,
  binding: ChallengeBinding,
  requestId: string,
  nowMs: number,
): ChallengeState {
  if (!hasExactKeys(rawReply, ["request_id", "status", "finding", "valid_until"])) return invalidReply();
  const parsedValid = parseTimeMs(rawReply.valid_until as string);
  if (parsedValid === null) return invalidReply();
  const validUntilMs = binding.expiresAtMs !== null ? Math.min(parsedValid, binding.expiresAtMs) : parsedValid;
  if (validUntilMs <= nowMs) return invalidReply();

  const finding = rawReply.finding;
  if (!isPlainObject(finding) || !hasExactKeys(finding, FINDING_KEYS) || finding.selected_alias !== "A") {
    return invalidReply();
  }
  const objection = finding.objection_code as ObjectionCode;
  if ((objection !== "peer_rs_stronger" && objection !== "peer_sector_stronger") || finding.recheck_code !== EXPECTED_RECHECK[objection]) {
    return invalidReply();
  }
  const peerAlias = finding.peer_alias as PeerAlias;
  const selected = binding.candidates.find((c) => c.alias === "A");
  const peer = peerAlias === "B" || peerAlias === "C" ? binding.candidates.find((c) => c.alias === peerAlias) : undefined;
  if (!selected || !peer) return invalidReply();

  const lims = verifiedLimitations(finding, binding, objection, selected, peer, peerAlias);
  if (!lims) return invalidReply();
  const cpId = finding.counterpoint_fact_id;
  const limStrings = lims.map((l) => formatLimitation(l, binding));
  const view = objection === "peer_rs_stronger"
    ? buildRsReviewedView(requestId, selected, peer, cpId !== null, limStrings, validUntilMs)
    : buildSectorReviewedView(requestId, selected, peer, cpId !== null, limStrings, validUntilMs);
  return { kind: "reviewed", view };
}

function verifyAbstainedReply(rawReply: Record<string, unknown>, binding: ChallengeBinding): ChallengeState {
  if (!hasAllowedKeys(rawReply, ["request_id", "status", "reason", "limitations"])) return invalidReply();
  const reason = rawReply.reason as AbstainReason;
  if (reason !== "no_supported_objection" && reason !== "model_abstained") return invalidReply();
  const lims = parseLimitations(rawReply.limitations ?? [], new Set(binding.candidates.map((c) => c.alias)));
  if (!lims) return invalidReply();
  const [selected, ...peers] = binding.candidates;
  if (reason === "no_supported_objection" && peers.some(peer =>
    peer.alias !== "A" && (validateFactorDirection("sector", peer, selected, binding.sectorRef, lims, peer.alias)
      || validateFactorDirection("rs", peer, selected, binding.sectorRef, lims, peer.alias))
  )) return invalidReply();
  const selectedSymbol = selected.symbol;
  return {
    kind: "abstained",
    title: reason === "no_supported_objection" ? "No verified peer advantage" : "No additional objection",
    detail: reason === "no_supported_objection"
      ? `No compared peer leads ${selectedSymbol} on the verified factors.`
      : "The review found no further challenge in these facts.",
    limitations: lims.map((l) => formatLimitation(l, binding)),
  };
}

export function verifyChallenge(
  reply: unknown,
  binding: ChallengeBinding,
  requestId: string,
  nowMs = Date.now(),
): ChallengeState {
  if (binding.expiresAtMs !== null && binding.expiresAtMs <= nowMs) return invalidReply();
  if (!isPlainObject(reply) || reply.request_id !== requestId || typeof reply.status !== "string") {
    return invalidReply();
  }
  if (reply.status === "reviewed") return verifyReviewedFinding(reply, binding, requestId, nowMs);
  if (reply.status === "abstained") return verifyAbstainedReply(reply, binding);
  if (reply.status === "changed") {
    if (!hasExactKeys(reply, ["request_id", "status"])) return invalidReply();
    return {
      kind: "server_changed",
      detail: "The scan changed during the review. Refresh to see the latest comparison.",
    };
  }
  if (reply.status === "unavailable") {
    if (!hasExactKeys(reply, ["request_id", "status", "code"])) return invalidReply();
    const code = reply.code as ChallengeUnavailableCode;
    if (!UNAVAILABLE_CODES.has(code)) return invalidReply();
    const copy = unavailableCopy(code);
    return code === "disabled" ? { kind: "disabled", ...copy } : { kind: "unavailable", code, ...copy };
  }
  return invalidReply();
}
