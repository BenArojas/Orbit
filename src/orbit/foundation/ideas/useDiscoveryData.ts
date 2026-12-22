import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { deferredEvidence } from "./domain/discoveryRows";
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
    if (now >= received && now < Math.min(expiry, received + 5000)) continue;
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
      .map(p => Math.min(Date.parse(p.valid_until ?? ""), Date.parse(p.received_at ?? "") + 5000)));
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

function nextBatch(ids: number[], schedule: Map<number, EvidenceSchedule>, visible: number[], now: number) {
  const ready = ids.filter(id => (schedule.get(id)?.due ?? 0) <= now);
  ready.sort((a, b) => (schedule.get(a)?.attempted ?? 0) - (schedule.get(b)?.attempted ?? 0));
  const paced = ready.find(id => schedule.get(id)?.paced);
  const priority = visible.filter(id => ready.includes(id)).slice(0, paced === undefined ? 2 : 1);
  if (paced !== undefined) priority.unshift(paced);
  return [...new Set([...priority, ...ready])].slice(0, 3);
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

function recordDue(schedule: Map<number, EvidenceSchedule>, batch: EvidenceBatch, ids: number[]) {
  const now = Date.now();
  for (const id of ids) {
    const error = batch.errors.find(row => row.conid === id);
    const item = batch.items.find(row => row.conid === id);
    const ttl = item?.missing.includes("quote") ? 8_000 : 20_000;
    if (error?.code === "not_in_universe") {
      schedule.set(id, { attempted: now, due: Infinity });
      continue;
    }
    const expires = Date.parse(item?.valid_until ?? "");
    const refresh = Number.isFinite(expires) ? Math.max(1000, Math.min(ttl, expires - now - 5000)) : ttl;
    const delay = error ? Math.max(1000, error.retry_after_ms ?? 20_000) : refresh;
    schedule.set(id, { attempted: now, due: now + delay, paced: deferredEvidence(error?.code ?? null) });
  }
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

export function useDiscoveryEvidence(demand: DiscoveryDemand, targets: React.MutableRefObject<number[]>) {
  const { enabled, connectionId, revision, snapshotId } = demand;
  const [state, setState] = useState(emptyState);
  const scheduled = useRef(new Map<number, EvidenceSchedule>());
  const roster = demand.candidates.map(c => c.conid).join(",");
  useEffect(() => {
    scheduled.current.clear();
    if (connectionId) setState(emptyState());
  }, [revision, connectionId]);
  useLayoutEffect(() => {
    const active = new Set(roster ? roster.split(",").map(Number) : []);
    for (const id of scheduled.current.keys()) if (!active.has(id)) scheduled.current.delete(id);
    const expire = () => setState(prev => prune(prev, active, Date.now()));
    expire();
    if (!enabled || !connectionId || !active.size) return;
    const interval = setInterval(expire, 1000);
    return () => clearInterval(interval);
  }, [roster, enabled, connectionId]);
  useEffect(() => {
    if (!enabled || !connectionId || !roster) return;
    const ids = roster.split(",").map(Number);
    const schedule = scheduled.current;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let retryDelay = 5000;
    const work = async () => {
      const selected = nextBatch(ids, schedule, targets.current, Date.now());
      if (!selected.length) {
        const due = Math.min(...ids.map(id => schedule.get(id)?.due ?? Date.now()));
        if (!Number.isFinite(due)) return;
        timer = setTimeout(work, Math.max(100, due - Date.now()));
        return;
      }
      const batch = await readBatch(connectionId, snapshotId, selected, controller.signal);
      if (controller.signal.aborted) return;
      if (!batch) {
        timer = setTimeout(work, retryDelay);
        retryDelay = Math.min(20_000, retryDelay * 2);
        return;
      }
      retryDelay = 5000;
      recordDue(schedule, batch, selected);
      setState(prev => publish(prev, batch, selected));
      timer = setTimeout(work, 200);
    };
    void work();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [enabled, connectionId, roster, revision, snapshotId, targets]);
  return state;
}
