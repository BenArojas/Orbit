import type { EvidenceSchedule } from "@/types/ideasDiscovery";
import type { EvidenceBatch } from "@/types/marketScanner";
import { deferredEvidence } from "./discoveryRows";

const CHART_RENEWAL_LEAD_MS = 24_000;
const BATCH_SIZE = 3;

export function nextEvidenceRead(ids: number[], schedule: Map<number, EvidenceSchedule>,
  visible: number[], background: boolean, now: number) {
  const due = (id: number) => schedule.get(id)?.[background ? "backgroundDue" : "due"] ?? 0;
  const ready = ids.filter(id => due(id) <= now);
  if (!ready.length) {
    return { ids: [], wait: Math.max(100, Math.min(...ids.map(due)) - now) };
  }
  ready.sort((a, b) => (schedule.get(a)?.attempted ?? 0) - (schedule.get(b)?.attempted ?? 0));
  const priority = ready.filter(id => schedule.get(id)?.paced).slice(0, 1);
  if (!background) {
    priority.push(...visible.filter(id => ready.includes(id)).slice(0, BATCH_SIZE - 1 - priority.length));
  }
  return { ids: [...new Set([...priority, ...ready])].slice(0, BATCH_SIZE), wait: 0 };
}

export function recordEvidenceRead(schedule: Map<number, EvidenceSchedule>, batch: EvidenceBatch,
  ids: number[], now: number) {
  for (const id of ids) {
    const error = batch.errors.find(row => row.conid === id);
    const item = batch.items.find(row => row.conid === id);
    if (error || !item) {
      const due = error?.code === "not_in_universe" ? Infinity : now + Math.max(1000, error?.retry_after_ms ?? 20_000);
      schedule.set(id, { attempted: now, due, backgroundDue: due, paced: deferredEvidence(error?.code ?? null) });
      continue;
    }
    const expires = Date.parse(item.valid_until ?? "");
    const ttl = item.missing.includes("quote") ? 8_000 : 20_000;
    const due = Number.isFinite(expires) ? Math.max(now + 1000, Math.min(now + ttl, expires - 5000)) : now + ttl;
    const backgroundDue = Number.isFinite(expires)
      ? Math.min(now + 40_000, Math.max(due, expires - CHART_RENEWAL_LEAD_MS))
      : now + 40_000;
    schedule.set(id, { attempted: now, due, backgroundDue });
  }
}
