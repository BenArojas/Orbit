import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { DISCOVERY_TRADE_MAX_AGE_MS } from "./domain/discoveryRows";
import { nextEvidenceRead, recordEvidenceRead } from "./domain/evidenceSchedule";
import { marketScannerApi } from "@/services/marketScannerApi";
import type { DiscoveryDemand, DiscoveryEvidenceState, EvidenceSchedule } from "@/types/ideasDiscovery";
import type { EvidenceBatch, PriceObservation } from "@/types/marketScanner";
import type { RowStamp } from "@/types/setupComparison";

function emptyState(): DiscoveryEvidenceState {
  return { evidence: new Map(), errors: new Map(), metadataByConid: new Map(), checked: null };
}

function expirePrices(prices: Map<number, PriceObservation>, now: number) {
  let changed = false;
  const next = new Map(prices);
  for (const [id, quote] of prices) {
    if (quote.state !== "live" && quote.state !== "delayed") continue;
    const expiry = Date.parse(quote.valid_until ?? "");
    const received = Date.parse(quote.received_at ?? "");
    if (now >= received && now < Math.min(expiry, received + DISCOVERY_TRADE_MAX_AGE_MS)) continue;
    next.set(id, { ...quote, last: null, state: "stale" });
    changed = true;
  }
  return changed ? next : prices;
}

function mergePrices(previous: Map<number, PriceObservation>, items: PriceObservation[],
  ids: number[], initial: boolean, now: number) {
  const next = new Map<number, PriceObservation>();
  for (const id of ids) {
    const old = previous.get(id);
    const incoming = items.find(item => item.conid === id);
    if (!incoming || (incoming.state === "missing" && !incoming.received_at && incoming.market_data_type === "unknown")) {
      if (old) next.set(id, old);
      else if (incoming && !initial) next.set(id, incoming);
    } else if (!initial || incoming.state !== "missing") {
      next.set(id, incoming);
    }
  }
  return expirePrices(next, now);
}

export function useDiscoveryPrices(connectionId: string | null, enabled: boolean, targets: string,
  prices: Map<number, PriceObservation>, setPrices: React.Dispatch<React.SetStateAction<Map<number, PriceObservation>>>) {
  useEffect(() => { setPrices(new Map()); }, [connectionId]);
  useEffect(() => {
    const next = Math.min(...Array.from(prices.values())
      .filter(p => p.state === "live" || p.state === "delayed")
      .map(p => Math.min(Date.parse(p.valid_until ?? ""), Date.parse(p.received_at ?? "") + DISCOVERY_TRADE_MAX_AGE_MS)));
    if (!Number.isFinite(next)) return;
    const timer = setTimeout(() => setPrices(prev => expirePrices(prev, Date.now())), Math.max(0, next - Date.now()));
    return () => clearTimeout(timer);
  }, [prices, enabled]);
  useEffect(() => {
    if (!enabled || !connectionId || !targets) return;
    const ids = targets.split(",").map(Number);
    let awaitingFirstSample = true;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const result = await marketScannerApi.prices(ids, connectionId, controller.signal);
        if (controller.signal.aborted || result.connection_id !== connectionId) return;
        const initial = awaitingFirstSample;
        awaitingFirstSample = false;
        setPrices(prev => mergePrices(prev, result.items, ids, initial, Date.now()));
      } catch {
        // The independent expiration timer also runs when a broker read stalls.
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(poll, 2000);
      }
    }
    void poll();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [enabled, connectionId, targets]);
}

function toRowStamp(batch: EvidenceBatch, item: EvidenceBatch["items"][number]): RowStamp {
  return {
    conid: item.conid,
    connectionId: batch.connection_id,
    snapshotId: batch.snapshot_id,
    checkedAt: batch.checked_at,
    validUntil: item.valid_until,
    sessionDate: batch.session_date,
    dailyAsOf: item.daily_as_of,
    intradayAsOf: item.intraday_as_of,
    posture: batch.posture,
    rulesRevision: batch.rules_revision,
    leaderRevision: batch.leader_revision,
  };
}

function publish(prev: DiscoveryEvidenceState, batch: EvidenceBatch, ids: number[]): DiscoveryEvidenceState {
  const evidence = new Map(prev.evidence);
  const errors = new Map(prev.errors);
  const metadataByConid = new Map(prev.metadataByConid);
  for (const id of ids) {
    const item = batch.items.find(x => x.conid === id);
    if (item) {
      evidence.set(id, item);
      errors.delete(id);
      metadataByConid.set(id, toRowStamp(batch, item));
    } else {
      const code = batch.errors.find(x => x.conid === id)?.code ?? "evidence_failed";
      const expires = Date.parse(evidence.get(id)?.valid_until ?? "");
      if (code === "not_in_universe" || !(expires > Date.now())) {
        evidence.delete(id);
        metadataByConid.delete(id);
      }
      errors.set(id, code);
    }
  }
  return { evidence, errors, metadataByConid, checked: batch.checked_at };
}

function prune(prev: DiscoveryEvidenceState, active: Set<number>, now: number) {
  const evidence = new Map([...prev.evidence].filter(([id, item]) =>
    active.has(id) && (!item.valid_until || Date.parse(item.valid_until) > now)));
  const metadataByConid = new Map([...prev.metadataByConid].filter(([id]) => evidence.has(id)));
  const errors = new Map([...prev.errors].filter(([id]) => active.has(id)));
  if (
    prev.evidence.size === evidence.size &&
    prev.errors.size === errors.size &&
    prev.metadataByConid.size === metadataByConid.size
  ) {
    return prev;
  }
  return { ...prev, evidence, errors, metadataByConid };
}

async function readBatch(connectionId: string, snapshotId: string | null, conids: number[], signal: AbortSignal) {
  try {
    const response = await marketScannerApi.evidence({ connection_id: connectionId, snapshot_id: snapshotId, conids }, signal);
    if (response.connection_id !== connectionId || response.snapshot_id !== snapshotId) return null;
    return response;
  } catch (err) {
    if (signal.aborted || (err as {status?: number})?.status === 409) return null;
    return {
      checked_at: new Date().toISOString(), items: [], connection_id: connectionId, snapshot_id: snapshotId,
      session_date: null, posture: null, rules_revision: "", leader_revision: null,
      errors: conids.map(conid => ({ conid, code: "evidence_failed" })),
    };
  }
}

function startEvidenceReads(connectionId: string, ids: number[], schedule: Map<number, EvidenceSchedule>,
  scope: React.MutableRefObject<DiscoveryDemand>, targets: React.MutableRefObject<number[]>,
  setState: React.Dispatch<React.SetStateAction<DiscoveryEvidenceState>>) {
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  let retryDelay = 5000;
  const work = async () => {
    timer = undefined;
    const { background, snapshotId } = scope.current;
    const next = nextEvidenceRead(ids, schedule, targets.current, background, Date.now());
    if (!next.ids.length) {
      if (Number.isFinite(next.wait)) timer = setTimeout(work, next.wait);
      return;
    }
    const batch = await readBatch(connectionId, snapshotId, next.ids, controller.signal);
    if (controller.signal.aborted) return;
    if (!batch) {
      timer = setTimeout(work, retryDelay);
      retryDelay = Math.min(20_000, retryDelay * 2);
      return;
    }
    retryDelay = 5000;
    recordEvidenceRead(schedule, batch, next.ids, Date.now());
    setState(prev => publish(prev, batch, next.ids));
    timer = setTimeout(work, scope.current.background ? 400 : 200);
  };
  void work();
  return {
    stop: () => { controller.abort(); clearTimeout(timer); },
    wake: () => {
      if (timer === undefined || retryDelay > 5000) return;
      clearTimeout(timer);
      void work();
    },
  };
}

export function useDiscoveryEvidence(demand: DiscoveryDemand, targets: React.MutableRefObject<number[]>) {
  const { enabled, connectionId, revision } = demand;
  const [state, setState] = useState(emptyState);
  const scheduled = useRef(new Map<number, EvidenceSchedule>());
  const scope = useRef(demand);
  const worker = useRef<ReturnType<typeof startEvidenceReads> | null>(null);
  const roster = demand.candidates.map(c => c.conid).sort((a, b) => a - b).join(",");
  useLayoutEffect(() => {
    scheduled.current.clear();
    if (connectionId) setState(emptyState());
  }, [revision, connectionId]);
  useLayoutEffect(() => {
    const returning = scope.current.background && !demand.background;
    scope.current = demand;
    if (returning) worker.current?.wake();
  }, [demand]);
  useLayoutEffect(() => {
    const active = new Set(roster ? roster.split(",").map(Number) : []);
    for (const id of scheduled.current.keys()) if (!active.has(id)) scheduled.current.delete(id);
    const expire = () => setState(prev => prune(prev, active, Date.now()));
    expire();
    if (!enabled || !connectionId || !active.size) return;
    const interval = setInterval(expire, 1000);
    return () => clearInterval(interval);
  }, [roster, enabled, connectionId]);
  useLayoutEffect(() => {
    if (!enabled || !connectionId || !roster) return;
    const reads = startEvidenceReads(connectionId, roster.split(",").map(Number), scheduled.current, scope, targets, setState);
    worker.current = reads;
    return () => { reads.stop(); worker.current = null; };
  }, [enabled, connectionId, roster, revision, targets]);
  return state;
}
