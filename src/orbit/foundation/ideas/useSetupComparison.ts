import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { SetupReviewSelection } from "@/types/agentReview";
import type { DiscoveryRow, DiscoveryState } from "@/types/ideasDiscovery";
import type { ComparisonCase, ComparisonInput, ComparisonState } from "@/types/setupComparison";
import { setupPlaybook } from "./domain/discoveryRows";
import { buildComparison } from "./domain/setupComparison";

function historicalCase(frozen: ComparisonCase): ComparisonCase {
  const facts = frozen.facts.map(fact => ({
    ...fact, rankedFirst: false, distancePct: null, distanceState: "unavailable" as const, priceReceivedAt: null,
  }));
  return { ...frozen, facts, headline: "Evidence changed.", whyFirst: null, counterpoint: null, limitations: [] };
}

function describeChange(
  frozen: ComparisonCase,
  live: ComparisonCase,
  discovery: DiscoveryState,
): string {
  if (!discovery.connected) {
    return "Disconnected. Only earlier completed bars are shown.";
  }
  if (discovery.selection.noLongerMatches) {
    return `${frozen.selected?.symbol ?? "Selected setup"} no longer matches the active filter.`;
  }
  const liveIds = new Set(live.facts.map((f) => f.conid));
  if (frozen.facts.some((f) => !liveIds.has(f.conid))) {
    return "One or more compared setups dropped out or no longer share the same evidence window.";
  }
  if (frozen.playbookId !== live.playbookId) {
    return "The active playbook changed since this comparison opened.";
  }
  return "Playbook rules or underlying completed-bar evidence changed since this comparison opened.";
}

function toComparisonInput(discovery: DiscoveryState): ComparisonInput {
  return {
    connected: discovery.connected,
    connectionId: discovery.connectionId,
    board: discovery.board,
    filters: discovery.filters,
    posture: discovery.posture,
    activePlaybooks: discovery.activePlaybooks,
    sectors: discovery.sectors,
    rankedVisibleRows: discovery.rankedVisibleRows,
    selectedRow: discovery.selectedRow,
    selection: discovery.selection,
    metadataByConid: discovery.metadataByConid,
    leaderRevision: discovery.leaderRevision,
  };
}

function resolveSingleSetupPlaybook(discovery: DiscoveryState, row: DiscoveryRow) {
  const explicit = setupPlaybook(row, discovery.selection);
  if (explicit && discovery.activePlaybooks.includes(explicit)) return explicit;
  if (row.brokerFiltered || row.evidence?.filter_state === "filtered") return undefined;
  const nearId = row.nearMiss?.evaluation.id;
  if (nearId && discovery.activePlaybooks.includes(nearId)) return nearId;
  return discovery.activePlaybooks[0];
}

export function setupReviewSelection(discovery: DiscoveryState, row: DiscoveryRow, comparison?: ComparisonState): SetupReviewSelection {
  const { connectionId, filters, metadataByConid, selection } = discovery;
  const playbook = setupPlaybook(row, selection);
  const current = connectionId && metadataByConid.get(row.candidate.conid)?.connectionId === connectionId;
  const compare = current && playbook && comparison?.expanded && comparison.status === "current"
    && comparison.activeCase.selected?.conid === row.candidate.conid
    && comparison.activeCase.playbookId === playbook;
  const peers = compare ? comparison.activeCase.peers.flatMap(({ conid }) => {
    const peer = discovery.rankedVisibleRows.find((candidate) => candidate.candidate.conid === conid);
    const ref = metadataByConid.get(conid)?.connectionId === connectionId ? peer?.evidence?.evidence_ref : null;
    return ref ? [ref] : [];
  }) : [];
  const board = discovery.board;
  const activeBoard = current && board && board.connection_id === connectionId
    && board.preset_id === filters.preset && (board.state === "fresh" || board.state === "partial")
    && board.rows.slice(0, filters.hygiene.limit).some(
      (candidate) => candidate.conid === row.candidate.conid && candidate.symbol === row.candidate.symbol,
    );
  const needsStoredSnapshot = filters.source === "broker" || (!row.candidate.fromLeaders && !row.candidate.fromWatchlists);
  const snapshotId = activeBoard
    ? board.snapshot_id
    : (current && needsStoredSnapshot ? metadataByConid.get(row.candidate.conid)?.snapshotId : undefined);
  const sector = discovery.sectors.find((item) => item.symbol === row.sectorEtf && item.coverage !== "missing");
  const resolvedPlaybook = peers.length
    ? (playbook && discovery.activePlaybooks.includes(playbook) ? playbook : undefined)
    : resolveSingleSetupPlaybook(discovery, row);
  return {
    kind: "setup", conid: row.candidate.conid, timeframe: "1d", connection_id: connectionId,
    selected_ref: current ? row.evidence?.evidence_ref : undefined,
    peer_refs: peers, sector_ref: current ? sector?.sector_ref : undefined,
    snapshot_id: snapshotId,
    source: filters.source,
    playbook_id: resolvedPlaybook,
  };
}

function useLiveComparison(discovery: DiscoveryState): ComparisonCase {
  const [tick, setTick] = useState(0);
  const liveCase = useMemo(() => buildComparison(toComparisonInput(discovery), Date.now()), [
    discovery.connected, discovery.connectionId, discovery.board, discovery.filters,
    discovery.posture, discovery.activePlaybooks, discovery.sectors, discovery.rankedVisibleRows,
    discovery.selectedRow, discovery.selection, discovery.metadataByConid, discovery.leaderRevision, tick,
  ]);
  const deadline = liveCase.expiresAtMs;
  useEffect(() => {
    if (deadline === null) return;
    const delay = Math.min(2_147_483_647, Math.max(0, deadline - Date.now()));
    const timer = setTimeout(() => setTick(t => t + 1), delay);
    return () => clearTimeout(timer);
  }, [deadline, tick]);
  return liveCase;
}

export function useSetupComparison(discovery: DiscoveryState): ComparisonState {
  const liveCase = useLiveComparison(discovery);
  const [pinned, setPinned] = useState<ComparisonCase | null>(null);
  const prevConnRef = useRef(discovery.connectionId);
  const switching = discovery.connectionId !== null && prevConnRef.current !== discovery.connectionId;
  const frozen = switching ? null : pinned;
  useEffect(() => {
    prevConnRef.current = discovery.connectionId;
    if (switching) setPinned(null);
  }, [discovery.connectionId, switching]);

  const canExpand = liveCase.status === "current" && liveCase.peers.length > 0;
  const changed = frozen && (!canExpand || liveCase.fingerprint !== frozen.fingerprint);
  const expand = useCallback(() => {
    if (!canExpand) return;
    discovery.setInspecting(false);
    setPinned(liveCase);
  }, [canExpand, discovery.setInspecting, liveCase]);
  const close = useCallback(() => setPinned(null), []);
  const refresh = useCallback(() => setPinned(canExpand ? liveCase : null), [canExpand, liveCase]);

  return {
    expanded: frozen !== null,
    status: changed ? "changed" : liveCase.status,
    activeCase: changed ? historicalCase(frozen) : liveCase,
    changeReason: changed ? describeChange(frozen, liveCase, discovery) : null,
    liveCase, canExpand, compareCount: canExpand ? liveCase.peers.length + 1 : 0,
    expand, close, refresh,
  };
}
