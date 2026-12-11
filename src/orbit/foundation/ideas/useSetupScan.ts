import { useQueries, useQuery } from "@tanstack/react-query";
import type { IdeasMarket } from "./useIdeasMarket";
import { analysisKey, ideasApi, type Analysis, type CandidatePool } from "./api";
import { nearMissResults, setupCoverage, setupPlaybookOrder, setupResults } from "./setupResults";
import { createConcurrencyLimiter } from "./requestQueue";

const limitAnalysis = createConcurrencyLimiter(6);
type PendingEntry = { conid: number; resolve: (value: Analysis) => void; reject: (err: unknown) => void };
let pendingBatch: PendingEntry[] = [];
let batchTimer: ReturnType<typeof setTimeout> | null = null;

async function flushAnalysisBatch() {
  const entries = pendingBatch;
  pendingBatch = [];
  batchTimer = null;
  const conids = Array.from(new Set(entries.map((e) => e.conid)));
  if (conids.length === 1) {
    try {
      const result = await limitAnalysis(() => ideasApi.analysis(conids[0]));
      entries.forEach((e) => e.resolve(result));
    } catch (err) {
      entries.forEach((e) => e.reject(err));
    }
    return;
  }
  try {
    const response = await ideasApi.analysisBatch(conids);
    for (const entry of entries) {
      const item = response.items[String(entry.conid)];
      if (item) entry.resolve(item);
      else entry.reject(new Error(response.errors[String(entry.conid)] ?? "Analysis unavailable"));
    }
  } catch {
    await Promise.all(entries.map(async (entry) => {
      try {
        entry.resolve(await limitAnalysis(() => ideasApi.analysis(entry.conid)));
      } catch (err) {
        entry.reject(err);
      }
    }));
  }
}

function enqueueBatchAnalysis(conid: number): Promise<Analysis> {
  return new Promise((resolve, reject) => {
    pendingBatch.push({ conid, resolve, reject });
    if (batchTimer === null) batchTimer = setTimeout(() => { void flushAnalysisBatch(); }, 10);
  });
}

export function useSetupScan(pool: CandidatePool, limit: number, market: IdeasMarket) {
  const connected = market.connection === "connected";
  const settings = useQuery({ queryKey: ["ideas", "playbooks"], queryFn: ideasApi.playbooks, enabled: connected });
  const posture = market.assessment.data?.posture;
  const playbooks = settings.data;
  const off = posture && playbooks ? setupPlaybookOrder.filter((id) => !playbooks[id].postures.includes(posture)) : [];
  const active = posture && playbooks ? setupPlaybookOrder.filter((id) => !off.includes(id)) : [];
  const enabled = connected && !!posture && !market.assessment.isError && active.length > 0;
  const candidates = pool.items.slice(0, limit);
  const queries = useQueries({ queries: candidates.map((item) => ({
    queryKey: [...analysisKey, item.conid], queryFn: () => enqueueBatchAnalysis(item.conid),
    staleTime: 60_000, retry: false, enabled,
  })) });
  const scanned = candidates.map((candidate, index) => {
    const query = queries[index];
    return { candidate, query, coverage: setupCoverage(query.data, active) };
  });
  const analyses = queries.map((query) => query.data);
  const rows = setupResults(candidates, analyses, active);
  const nearMisses = nearMissResults(candidates, analyses, active);
  return { active, connected, enabled, nearMisses, off, posture, queries, rows, scanned, settings };
}

