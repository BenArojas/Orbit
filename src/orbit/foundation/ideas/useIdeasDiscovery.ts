import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { marketScannerApi } from "@/services/marketScannerApi";
import { sectorRotationApi } from "@/services/sectorRotationApi";
import type {
  BoardSnapshot,
  PriceObservation,
  ScannerHygieneFilters,
} from "@/types/marketScanner";
import type {
  DiscoveryBucket,
  DiscoveryFeedStatus,
  DiscoveryFilters,
  DiscoveryRow,
  DiscoveryState,
  SelectionState,
} from "@/types/ideasDiscovery";
import { ideasApi, type CandidatePool, type PlaybookId } from "./api";
import { useDiscoveryEvidence, useDiscoveryPrices } from "./useDiscoveryData";
import type { IdeasMarket } from "./useIdeasMarket";
import { setupPlaybookOrder } from "./setupResults";
import {
  BOARD_INTERVAL_MS,
  buildDiscoveryRows,
  computeCoverage,
  filterVisibleRows,
  mergeCandidates,
  reconcileSelection,
  selectCandidate,
  summarizeSectors,
} from "./domain/discoveryRows";

const BACKOFF_MS = [40_000, 80_000, 120_000] as const;
const VISIBLE_QUOTES = 5;
const SETUP_PAGE_SIZE = VISIBLE_QUOTES - 1;
const EMPTY_SECTORS: readonly import("@/types/sectorRotation").SectorRotationRow[] = [];

export const DEFAULT_DISCOVERY_HYGIENE: ScannerHygieneFilters = {
  min_price: 5,
  min_avg_dollar_volume: 5_000_000,
  min_daily_swing_pct: 1.5,
  limit: 25,
};

export const DEFAULT_DISCOVERY_FILTERS: DiscoveryFilters = {
  preset: "top_gainers",
  hygiene: DEFAULT_DISCOVERY_HYGIENE,
  source: "all",
  playbook: "all",
  sector: null,
  bucket: "matches",
};

function useDocumentVisible(): boolean {
  const [docVisible, setDocVisible] = useState(
    () => typeof document === "undefined" || document.visibilityState !== "hidden",
  );
  useEffect(() => {
    if (typeof document === "undefined") return;
    const onVis = () => setDocVisible(document.visibilityState !== "hidden");
    document.addEventListener("visibilitychange", onVis);
    return () => document.removeEventListener("visibilitychange", onVis);
  }, []);
  return docVisible;
}

function useCompactPageSize(): number {
  const [size, setSize] = useState(() =>
    typeof window !== "undefined" && window.innerHeight <= 760 ? 3 : SETUP_PAGE_SIZE,
  );
  useEffect(() => {
    if (typeof window === "undefined") return;
    const onResize = () => setSize(window.innerHeight <= 760 ? 3 : SETUP_PAGE_SIZE);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  return size;
}

function useStaleBoard(source: string | null) {
  const [expired, setExpired] = useState<string | null>(null);
  useEffect(() => {
    if (!source) return;
    const delay = Date.parse(source) + 2 * BOARD_INTERVAL_MS - Date.now();
    const timer = setTimeout(() => setExpired(source), Math.max(0, delay));
    return () => clearTimeout(timer);
  }, [source]);
  return !!source && expired === source;
}

export function useIdeasDiscovery({
  scannerOpen = false,
  visible,
  chartOpen,
  market,
  pool,
}: {
  scannerOpen?: boolean;
  visible: boolean;
  chartOpen: boolean;
  market: IdeasMarket;
  pool: CandidatePool | undefined;
}): DiscoveryState {
  const docVisible = useDocumentVisible();
  const pageSize = useCompactPageSize();
  const connected = market.connection === "connected";
  const connectionId = connected ? market.connectionId : null;
  const activeRoute = visible && docVisible;

  const [paused, setPausedState] = useState(false);
  const [filters, setFilters] = useState<DiscoveryFilters>(DEFAULT_DISCOVERY_FILTERS);
  const [scannerPage, setScannerPage] = useState(0);
  const [page, setPage] = useState(0);
  const [board, setBoard] = useState<BoardSnapshot | null>(null);
  const staleBoard = useStaleBoard(board?.source_as_of ?? null);
  const [boardError, setBoardError] = useState<string | null>(null);
  const [missedCycles, setMissedCycles] = useState(0);
  const [pricesByConid, setPricesByConid] = useState<Map<number, PriceObservation>>(() => new Map());
  const [selection, setSelection] = useState<SelectionState>({
    selectedConid: null,
    chosenPlaybook: null,
    droppedRow: null,
    noLongerMatches: false,
  });
  const clearSelection = useCallback(() => {
    setSelection({ selectedConid: null, chosenPlaybook: null, droppedRow: null, noLongerMatches: false });
  }, []);
  const [inspecting, setInspecting] = useState(false);
  const [frozenOrder, setFrozenOrder] = useState<number[] | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const [manualTick, setManualTick] = useState(0);

  const generationRef = useRef(0);
  const prevConnectionRef = useRef<string | null>(connectionId);

  const settingsQuery = useQuery({
    queryKey: ["ideas", "playbooks"],
    queryFn: ideasApi.playbooks,
    enabled: connected,
    staleTime: 60_000,
    retry: false,
  });

  const sectorsQuery = useQuery({
    queryKey: ["sectors", "rotation-strip", connectionId ?? "disconnected"],
    queryFn: sectorRotationApi.strip,
    enabled: connected && activeRoute && !paused && !chartOpen && !market.assessment.isPending,
    refetchInterval: 60_000,
    staleTime: 60_000,
    retry: false,
  });

  const posture = market.assessment.isError ? null : market.assessment.data?.posture ?? null;
  const activePlaybooks = useMemo<PlaybookId[]>(() => {
    const pb = settingsQuery.data;
    if (!posture || !pb) return [];
    return setupPlaybookOrder.filter((id) => pb[id]?.postures?.includes(posture));
  }, [posture, settingsQuery.data]);

  // Reset connection-scoped state on disconnect or account/connection switch
  useEffect(() => {
    const prev = prevConnectionRef.current;
    if (prev !== connectionId) {
      generationRef.current += 1;
      prevConnectionRef.current = connectionId;
      setPricesByConid(new Map());
      setFrozenOrder(null);
      if (connectionId === null) {
        // Disconnected: hide live prices, keep last board for reference with Offline status
        setBoardError(null);
      } else {
        // New connection: never retain prior account's board, evidence, or selection
        setBoard(null);
        setSelection({ selectedConid: null, chosenPlaybook: null, droppedRow: null, noLongerMatches: false });
        setMissedCycles(0);
        setBoardError(null);
      }
    }
  }, [connectionId]);

  // Clock 1: Membership scan every 20s while Ideas is visible & connected (including across tabs and chart open)
  useEffect(() => {
    if (!activeRoute || !connected || paused || !connectionId) return;
    const gen = generationRef.current;
    let cancelled = false;
    let timerId: ReturnType<typeof setTimeout> | null = null;
    let failures = 0;
    const controller = new AbortController();

    const scheduleNext = (delayMs: number) => {
      if (cancelled) return;
      timerId = setTimeout(() => { void runCycle(); }, delayMs);
    };

    const runCycle = async () => {
      if (cancelled) return;
      const startedAt = performance.now();
      try {
        const snap = await marketScannerApi.board(
          { preset_id: filters.preset, filters: filters.hygiene },
          controller.signal,
        );
        if (cancelled || gen !== generationRef.current) return;
        if (snap.state === "unavailable") {
          failures += 1;
          setMissedCycles((m) => m + 1);
          setBoardError(snap.note ?? "Scanner source unavailable.");
          const backoff = BACKOFF_MS[Math.min(failures - 1, BACKOFF_MS.length - 1)];
          scheduleNext(backoff);
        } else if (snap.state === "disconnected" || snap.connection_id !== connectionId) {
          setBoard(null);
          setBoardError("Waiting for the current broker connection.");
          setPricesByConid(new Map());
          scheduleNext(BOARD_INTERVAL_MS);
        } else {
          failures = 0;
          setMissedCycles(0);
          setBoardError(null);
          setBoard(snap);
          setAnnouncement(`Scan updated with ${snap.rows.length} broker candidates.`);
          const elapsed = performance.now() - startedAt;
          scheduleNext(Math.max(1_000, BOARD_INTERVAL_MS - elapsed));
        }
      } catch (err) {
        if (cancelled || controller.signal.aborted || gen !== generationRef.current) return;
        failures += 1;
        setMissedCycles((m) => m + 1);
        setBoardError(err instanceof Error ? err.message : "Scanner request failed.");
        const backoff = BACKOFF_MS[Math.min(failures - 1, BACKOFF_MS.length - 1)];
        scheduleNext(backoff);

      }
    };

    void runCycle();
    return () => {
      cancelled = true;
      controller.abort();
      if (timerId !== null) clearTimeout(timerId);
    };
  }, [activeRoute, connected, paused, filters.preset, filters.hygiene, connectionId, manualTick]);

  const candidates = useMemo(() => mergeCandidates(pool, board), [pool, board]);
  const demand = activeRoute && connected && !paused && (!board || board.connection_id === connectionId);
  const priority = useRef<number[]>([]);
  const revision = JSON.stringify([connectionId, filters.preset, filters.hygiene, posture,
    market.assessment.data?.evidence_session, settingsQuery.data, pool?.rs.source_revision, pool?.rs.status,
    pool?.items.map(item => [item.conid, item.leader, item.lists.length > 0]), manualTick]);
  const {
    evidence: evidenceByConid,
    errors: errorsByConid,
    metadataByConid,
    checked: lastCheckedAt,
  } = useDiscoveryEvidence({
    connectionId, snapshotId: board?.snapshot_id ?? null, enabled: demand, background: chartOpen, revision, candidates,
  }, priority);
  const sectors = sectorsQuery.data ?? (EMPTY_SECTORS as import("@/types/sectorRotation").SectorRotationRow[]);
  const sectorSummary = useMemo(() => summarizeSectors(sectors), [sectors]);

  const rankedAllRows = useMemo(
    () =>
      buildDiscoveryRows({
        candidates,
        evidenceByConid,
        errorsByConid,
        pricesByConid,
        sectors,
        activePlaybooks,
        sourceFilter: filters.source,
      }),
    [candidates, evidenceByConid, errorsByConid, pricesByConid, sectors, activePlaybooks, filters.source],
  );

  const brokerRows = useMemo(() => {
    const rows = filters.source === "all" ? rankedAllRows : buildDiscoveryRows({
      candidates, evidenceByConid, errorsByConid, pricesByConid, sectors, activePlaybooks, sourceFilter: "broker",
    });
    return rows.filter(row => row.candidate.fromBroker)
      .sort((a, b) => (a.candidate.providerRank ?? 999) - (b.candidate.providerRank ?? 999));
  }, [rankedAllRows, filters.source, candidates, evidenceByConid, errorsByConid, pricesByConid, sectors, activePlaybooks]);
  const scannerPages = Math.max(1, Math.ceil(brokerRows.length / VISIBLE_QUOTES));
  const brokerPage = Math.min(scannerPage, scannerPages - 1);
  const scannerRows = brokerRows.slice(brokerPage * VISIBLE_QUOTES, (brokerPage + 1) * VISIBLE_QUOTES);

  const rankedVisibleRows = useMemo(
    () => filterVisibleRows(rankedAllRows, filters),
    [rankedAllRows, filters],
  );

  // Defer reordering while inspecting a row; surface "New ranking" action
  const rankedOrderIds = useMemo(() => rankedVisibleRows.map((r) => r.candidate.conid), [rankedVisibleRows]);
  const pendingRanking = useMemo(() => {
    if (!frozenOrder || frozenOrder.length === 0) return false;
    if (frozenOrder.length !== rankedOrderIds.length) return true;
    return frozenOrder.some((id, idx) => rankedOrderIds[idx] !== id);
  }, [frozenOrder, rankedOrderIds]);

  const visibleRows = useMemo<DiscoveryRow[]>(() => {
    if (!frozenOrder || !inspecting) return rankedVisibleRows;
    const byId = new Map(rankedVisibleRows.map((r) => [r.candidate.conid, r]));
    const ordered: DiscoveryRow[] = [];
    for (const id of frozenOrder) {
      const row = byId.get(id);
      if (row) {
        ordered.push(row);
        byId.delete(id);
      }
    }
    return ordered;
  }, [frozenOrder, inspecting, rankedVisibleRows]);

  const totalPages = Math.max(1, Math.ceil(visibleRows.length / pageSize));
  const safePage = Math.min(page, totalPages - 1);
  const pageRows = useMemo(
    () => visibleRows.slice(safePage * pageSize, (safePage + 1) * pageSize),
    [visibleRows, safePage, pageSize],
  );

  const inspected = useRef<DiscoveryRow | null>(null);
  useEffect(() => {
    const retained = inspected.current;
    setSelection((prev) => {
      if (retained && retained.candidate.conid === prev.selectedConid &&
          !rankedAllRows.some(row => row.candidate.conid === prev.selectedConid)) {
        if (prev.noLongerMatches && !prev.droppedRow?.price) return prev;
        return { ...prev, chosenPlaybook: null, noLongerMatches: true, droppedRow: {
          ...retained, price: null, dayChangePct: null, status: "missing", matchedPlaybooks: [], primaryPlaybook: null, nearMiss: null,
        } };
      }
      const next = reconcileSelection(prev, visibleRows, rankedAllRows);
      if (
        prev.selectedConid === next.selectedConid &&
        prev.chosenPlaybook === next.chosenPlaybook &&
        prev.noLongerMatches === next.noLongerMatches &&
        prev.droppedRow === next.droppedRow
      ) {
        return prev;
      }
      return next;
    });
  }, [visibleRows, rankedAllRows]);

  const selectedRow = useMemo<DiscoveryRow | null>(() => {
    if (selection.noLongerMatches && selection.droppedRow) return selection.droppedRow;
    return (
      visibleRows.find((r) => r.candidate.conid === selection.selectedConid) ??
      rankedAllRows.find((r) => r.candidate.conid === selection.selectedConid) ??
      pageRows[0] ??
      null
    );
  }, [selection, visibleRows, rankedAllRows, pageRows]);

  useEffect(() => {
    inspected.current = selectedRow;
  }, [selectedRow]);
  const targetIds = (scannerOpen ? scannerRows : pageRows).map(row => row.candidate.conid);
  const selectedId = selectedRow?.candidate.conid;
  if (!scannerOpen && selectedId && !selection.noLongerMatches && !targetIds.includes(selectedId)) targetIds.unshift(selectedId);
  priority.current = targetIds;
  useDiscoveryPrices(connectionId, demand && !chartOpen, targetIds.slice(0, VISIBLE_QUOTES).sort((a, b) => a - b).join(","),
    pricesByConid, setPricesByConid);

  const coverage = useMemo(() => computeCoverage(candidates, rankedAllRows), [candidates, rankedAllRows]);

  const feedStatus: DiscoveryFeedStatus = useMemo(() => {
    if (!connected) return "offline";
    if (paused) return "paused";
    if (board && (staleBoard || missedCycles >= 2)) return "stale";
    if (boardError && !board) return "unavailable";
    if (sectorSummary.missingNames.length > 0 || coverage.missing > 0 || coverage.failed + coverage.deferred + coverage.ineligible > 0 || boardError) {
      return "partial";
    }
    return "rescanning";
  }, [connected, paused, staleBoard, missedCycles, boardError, board, sectorSummary.missingNames.length, coverage.missing, coverage.failed, coverage.deferred, coverage.ineligible]);

  const applyFilters = useCallback((next: Partial<DiscoveryFilters>) => {
    const hygieneChanged = next.hygiene && JSON.stringify(next.hygiene) !== JSON.stringify(filters.hygiene);
    if ((next.preset && next.preset !== filters.preset) || hygieneChanged) {
      generationRef.current += 1;
      setBoard(null);
      setScannerPage(0);
      setBoardError(null);
      setMissedCycles(0);
    }
    setFilters(prev => ({ ...prev, ...next, hygiene: hygieneChanged ? next.hygiene! : prev.hygiene }));
    setPage(0);
    clearSelection();
    setFrozenOrder(null);
  }, [filters.hygiene, filters.preset]);

  const setSector = useCallback((sector: string | null) => {
    setFilters((prev) => ({ ...prev, sector: prev.sector === sector ? null : sector }));
    setPage(0);
    clearSelection();
    setFrozenOrder(null);
  }, []);

  const setBucket = useCallback((bucket: DiscoveryBucket) => {
    setFilters((prev) => ({ ...prev, bucket }));
    setPage(0);
    clearSelection();
    setFrozenOrder(null);
  }, []);

  const selectConid = useCallback((conid: number) => {
    setSelection((prev) => selectCandidate(prev, conid));
  }, []);

  const setChosenPlaybook = useCallback((id: PlaybookId) => {
    setSelection((prev) => ({ ...prev, chosenPlaybook: id }));
  }, []);

  const handleSetInspecting = useCallback(
    (nextInspecting: boolean) => {
      setInspecting(nextInspecting);
      if (nextInspecting && frozenOrder === null && rankedOrderIds.length > 0) {
        setFrozenOrder(rankedOrderIds);
      }
      if (!nextInspecting) {
        setFrozenOrder(null);
      }
    },
    [frozenOrder, rankedOrderIds],
  );

  const acceptRanking = useCallback(() => {
    setFrozenOrder(null);
    if (selection.noLongerMatches) clearSelection();
    else {
      const index = rankedOrderIds.indexOf(selection.selectedConid ?? -1);
      if (index >= 0) setPage(Math.floor(index / pageSize));
    }
  }, [selection, rankedOrderIds, pageSize]);

  const setPaused = useCallback((nextPaused: boolean) => {
    setPausedState(nextPaused);
  }, []);

  const retry = useCallback(() => {
    setBoardError(null);
    setManualTick((t) => t + 1);
  }, []);

  return {
    connectionId,
    connected,
    feedStatus,
    paused,
    setPaused,
    retry,
    filters,
    applyFilters,
    setSector,
    setBucket,
    board,
    boardError,
    sourceAsOf: board?.source_as_of ?? null,
    lastCheckedAt,
    sectors,
    sectorsLoading: sectorsQuery.isFetching || (connected && !paused && market.assessment.isPending),
    sectorSummary,
    posture,
    activePlaybooks,
    allRows: rankedAllRows,
    rankedVisibleRows,
    scanner: { rows: scannerRows, page: brokerPage, pages: scannerPages, setPage: setScannerPage,
      count: brokerRows.length, checked: brokerRows.filter(row => row.evidence !== null).length },
    visibleRows,
    pageRows,
    metadataByConid,
    leaderRevision: pool?.rs?.source_revision ?? null,
    page: safePage,
    pageSize,
    totalPages,
    setPage: (next) => {
      setPage(next);
      const row = visibleRows[next * pageSize];
      if (row) selectConid(row.candidate.conid);
    },
    selection,
    selectedRow,
    selectConid,
    setChosenPlaybook,
    setInspecting: handleSetInspecting,
    pendingRanking: pendingRanking || selection.noLongerMatches,
    acceptRanking,
    coverage,
    announcement,
  };
}
