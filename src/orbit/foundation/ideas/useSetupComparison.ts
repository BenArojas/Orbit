import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { DiscoveryState } from "@/types/ideasDiscovery";
import type { ComparisonCase, ComparisonInput, ComparisonState } from "@/types/setupComparison";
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
