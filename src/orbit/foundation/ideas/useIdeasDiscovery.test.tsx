import { act, cleanup, renderHook } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { marketScannerApi as api } from "@/services/marketScannerApi";
import { sectorRotationApi } from "@/services/sectorRotationApi";
import type { BoardSnapshot, EvidenceBatch, PriceBatch } from "@/types/marketScanner";
import { ideasApi, type CandidatePool, type Playbooks } from "./api";
import { useIdeasDiscovery } from "./useIdeasDiscovery";
import { useSetupComparison } from "./useSetupComparison";
import type { IdeasMarket } from "./useIdeasMarket";

const stamp = (offset = 0) => new Date(Date.now() + offset).toISOString();
const board = (id: number): BoardSnapshot => ({
  connection_id: "session", snapshot_id: String(id), preset_id: "top_gainers", source_as_of: stamp(),
  served_at: stamp(), state: "fresh", cached: false, note: null,
  rows: [{ conid: id, symbol: "TEST" + id, company_name: null, provider_rank: 1, scan_value: null }],
});
const prices = (id: number): PriceBatch => ({
  connection_id: "session", served_at: stamp(), items: [{ conid: id, last: 11, prior_close: 10,
    high: 12, low: 9, volume: 5000, received_at: stamp(), valid_until: stamp(5000), state: "live", market_data_type: "live" }],
});
function batch(id: number): EvidenceBatch {
  return { connection_id: "session", snapshot_id: String(id), checked_at: stamp(), posture: "healthy",
    session_date: null, rules_revision: "a", leader_revision: null, items: [],
    errors: [{ conid: id, code: "history_budget_exceeded", retry_after_ms: 5000 }] };
}
function mount(scannerOpen = false, pool?: CandidatePool) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } });
  const market = { connection: "connected", connectionId: "session",
    assessment: { data: { posture: "healthy" } } } as IdeasMarket;
  const hook = renderHook(({visible, chartOpen, source}) => useIdeasDiscovery({scannerOpen, visible, chartOpen, market, pool: source}), {
    initialProps: {visible:true, chartOpen:false, source: pool},
    wrapper: ({children}: {children:ReactNode}) => <QueryClientProvider client={client}>{children}</QueryClientProvider>,
  });
  act(() => hook.result.current.setBucket("all"));
  return hook;
}
const advance = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
beforeEach(() => {
  vi.useFakeTimers();
  vi.spyOn(ideasApi,"playbooks").mockResolvedValue({bo:{postures:["healthy"]}} as Playbooks);
  vi.spyOn(sectorRotationApi,"strip").mockResolvedValue([]);
  vi.spyOn(api,"board").mockResolvedValue(board(1));
  vi.spyOn(api,"evidence").mockImplementation(async req=>batch(req.conids[0]));
  vi.spyOn(api,"prices").mockImplementation(async () => new Promise<PriceBatch>(()=>{}));
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.useRealTimers(); });

it("allows a newly admitted line one polling interval to deliver its first quote", async () => {
  const missing = prices(1);
  missing.items[0] = { ...missing.items[0], last: null, state: "missing" };
  vi.mocked(api.prices).mockResolvedValue(missing);
  const { result } = mount();
  await advance(0);
  expect(result.current.selectedRow?.price).toBeNull();
  await advance(2000);
  expect(result.current.selectedRow?.price?.state).toBe("missing");
});

it("polls unchanged visible contracts once per interval and expires quotes while paused", async () => {
  vi.mocked(api.prices).mockResolvedValueOnce(prices(1));
  const {result} = mount();
  await advance(0);
  expect(result.current.selectedRow?.price?.last).toBe(11);
  expect(api.prices).toHaveBeenCalledTimes(1);
  await advance(2000);
  expect(api.prices).toHaveBeenCalledTimes(2);
  act(() => result.current.setPaused(true));
  await advance(3001);
  expect(result.current.selectedRow?.price?.last).toBeNull();
  expect(api.prices).toHaveBeenCalledTimes(2);
});

it("keeps a fresh quote through an empty poll without moving its deadline", async () => {
  const sample = prices(1);
  vi.mocked(api.prices).mockResolvedValueOnce(sample).mockResolvedValue({ ...sample, items: [] });
  const { result } = mount();
  await advance(0);
  await advance(4000);
  expect(result.current.selectedRow?.price?.last).toBe(11);
  await advance(1001);
  expect(result.current.selectedRow?.price).toMatchObject({ state: "stale", last: null });
});

it("honors an explicit stale quote immediately even if the last observation has time left", async () => {
  const sample = prices(1);
  vi.mocked(api.prices).mockResolvedValueOnce(sample).mockResolvedValue({
    ...sample, items: [{ ...sample.items[0], state: "stale", last: null }],
  });
  const { result } = mount();
  await advance(0);
  await advance(2000);
  expect(result.current.selectedRow?.price).toMatchObject({ state: "stale", last: null });
});

it("keeps a quiet active-stream trade live through a 45s deadline and expires afterward", async () => {
  const quiet: PriceBatch = {
    connection_id: "session", served_at: stamp(),
    items: [{
      conid: 1, last: 11, prior_close: 10, high: 12, low: 9, volume: 5000,
      received_at: stamp(), valid_until: stamp(45_000), state: "live", market_data_type: "live",
    }],
  };
  vi.mocked(api.prices).mockResolvedValueOnce(quiet).mockResolvedValue({ ...quiet, items: [] });
  const { result } = mount();
  await advance(0);
  await advance(25_000);
  expect(result.current.selectedRow?.price).toMatchObject({ state: "live", last: 11 });
  await advance(20_001);
  expect(result.current.selectedRow?.price).toMatchObject({ state: "stale", last: null });
});

it("renews evidence during long chart visits without polling visible quotes", async () => {
  vi.mocked(api.evidence).mockImplementation(async () => ({
    ...batch(1), errors: [], items: [{ conid: 1, valid_until: stamp(60_000), missing: [],
      filter_state: "verified", analysis: { playbooks: [] } } as unknown as EvidenceBatch["items"][number]],
  }));
  const { result, rerender } = mount();
  const showChart = (chartOpen: boolean) => rerender({ visible: true, chartOpen, source: undefined });
  await advance(0);
  showChart(true);
  await advance(10_000);
  showChart(false);
  expect(result.current.coverage.checked).toBe(1);
  expect(api.evidence).toHaveBeenCalledTimes(1);
  showChart(true);
  await advance(51_000);
  expect(api.evidence).toHaveBeenCalledTimes(2);
  expect(result.current.coverage.checked).toBe(1);
  const priceReads = vi.mocked(api.prices).mock.calls.length;
  await advance(60_000);
  expect(api.prices).toHaveBeenCalledTimes(priceReads);
  expect(api.evidence).toHaveBeenCalledTimes(4);
  showChart(false);
  expect(result.current.coverage.checked).toBe(1);
  expect(api.evidence).toHaveBeenCalledTimes(4);
});

it("finishes a slow read across a board rotation and uses the next snapshot on refresh", async () => {
  vi.mocked(api.board).mockResolvedValueOnce(board(1)).mockResolvedValue({ ...board(1), snapshot_id: "second" });
  let finish!: (value: EvidenceBatch) => void;
  vi.mocked(api.evidence).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  const { result } = mount();
  await advance(0);
  await advance(20_001);
  expect(result.current.board?.snapshot_id).toBe("second");
  expect(api.evidence).toHaveBeenCalledTimes(1);
  finish({ ...batch(1), errors: [], items: [{ conid: 1, missing: [], valid_until: stamp(60_000),
    filter_state: "verified", analysis: { playbooks: [] } } as unknown as EvidenceBatch["items"][number]] });
  await advance(0);
  expect(result.current.metadataByConid.get(1)?.snapshotId).toBe("1");
  await advance(20_001);
  expect(vi.mocked(api.evidence).mock.calls[1][0].snapshot_id).toBe("second");
});

it("does not publish late chart reads after pause and stops background requests while hidden", async () => {
  let finish!: (value: EvidenceBatch) => void;
  vi.mocked(api.evidence).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  const { result, rerender } = mount();
  await advance(0);
  rerender({ visible: true, chartOpen: true, source: undefined });
  act(() => result.current.setPaused(true));
  expect(vi.mocked(api.evidence).mock.calls[0][1]?.aborted).toBe(true);
  finish(batch(1));
  await advance(65_000);
  expect(result.current.coverage.deferred).toBe(0);
  expect(api.evidence).toHaveBeenCalledTimes(1);
  rerender({ visible: false, chartOpen: true, source: undefined });
  act(() => result.current.setPaused(false));
  await advance(65_000);
  expect(api.evidence).toHaveBeenCalledTimes(1);
});

it("activates leader-only rows when the same revision becomes available", async () => {
  const pool: CandidatePool = {
    items: [{ conid: 2, symbol: "NEW", name: null, lists: [], leader: true }],
    watchlists: [],
    rs: { status: "stale", items: [], source_revision: "r1" } as unknown as CandidatePool["rs"],
  };
  const { result, rerender } = mount(false, pool);
  await advance(0);
  expect(result.current.coverage.leaderCount).toBe(0);
  expect(api.evidence).not.toHaveBeenCalledWith(expect.objectContaining({ conids: expect.arrayContaining([2]) }), expect.anything());
  rerender({ visible: true, chartOpen: false, source: { ...pool, rs: { ...pool.rs, status: "available" } } });
  await advance(0);
  expect(result.current.coverage.leaderCount).toBe(1);
  expect(vi.mocked(api.evidence).mock.calls.slice(-1)[0]?.[0].conids).toContain(2);
});

it("does not retry rejected membership until the source changes", async () => {
  vi.mocked(api.evidence).mockResolvedValue({
    ...batch(1), errors: [{ conid: 1, code: "not_in_universe" }],
  });
  const { result } = mount();
  await advance(0);
  await advance(45_000);
  expect(result.current.coverage).toMatchObject({ ineligible: 1, checked: 0, failed: 0 });
  expect(api.evidence).toHaveBeenCalledTimes(1);
  act(() => result.current.retry());
  await advance(0);
  expect(api.evidence).toHaveBeenCalledTimes(2);
});

it("retries rejected and mismatched evidence without publishing across connections", async () => {
  vi.mocked(api.evidence).mockRejectedValueOnce({ status: 409 })
    .mockResolvedValueOnce({ ...batch(1), connection_id: "other" })
    .mockResolvedValue(batch(1));
  const { result } = mount();
  await advance(0);
  await advance(5000);
  expect(result.current.coverage.deferred).toBe(0);
  expect(api.evidence).toHaveBeenCalledTimes(2);
  await advance(10_000);
  expect(result.current.coverage.deferred).toBe(1);
  expect(api.evidence).toHaveBeenCalledTimes(3);
});

it("keeps valid evidence during transient failures and drops it on expiry", async () => {
  const item = { conid: 1, valid_until: stamp(25_000), missing: [], filter_state: "verified",
    analysis: { playbooks: [] } } as unknown as EvidenceBatch["items"][number];
  vi.mocked(api.evidence).mockResolvedValueOnce({ ...batch(1), items: [item], errors: [] })
    .mockResolvedValue({ ...batch(1), errors: [{ conid: 1, code: "evaluation_unavailable" }] });
  const { result } = mount();
  await advance(0);
  await advance(21_000);
  expect(api.evidence).toHaveBeenCalledTimes(2);
  expect(result.current.coverage).toMatchObject({ checked: 1, failed: 0 });
  expect(result.current.metadataByConid.has(1)).toBe(true);
  await advance(5_000);
  expect(result.current.coverage).toMatchObject({ checked: 0, failed: 1 });
  expect(result.current.metadataByConid.has(1)).toBe(false);
});

it("evaluates replacements in same-size scans and retries paced errors only when due",async()=>{
  vi.mocked(api.board).mockResolvedValueOnce(board(1)).mockResolvedValue(board(2));
  const {result}=mount();
  await advance(0);
  await advance(4900);
  expect(result.current.coverage).toMatchObject({ failed: 0, deferred: 1, checked: 0, missing: 0 });
  expect(api.evidence).toHaveBeenCalledTimes(1);
  await advance(200);
  expect(api.evidence).toHaveBeenCalledTimes(2);
  await advance(14900);
  await advance(1);
  expect(api.board).toHaveBeenCalledTimes(2);
  expect(result.current.board?.rows[0].conid).toBe(2);
  expect(result.current.selection.noLongerMatches).toBe(true);
  expect(result.current.selectedRow?.candidate.conid).toBe(1);
  act(() => result.current.acceptRanking());
  expect(result.current.selectedRow?.candidate.conid).toBe(2);
  expect(vi.mocked(api.evidence).mock.calls.slice(-1)[0]?.[0].conids).toEqual([2]);
});

it("doesn't overlap slow price reads and suspends visible quotes while keeping chart scans",async()=>{
  const {rerender}=mount();
  await advance(0);
  await advance(7000);
  expect(api.prices).toHaveBeenCalledTimes(1);
  rerender({visible:true,chartOpen:true,source:undefined});
  await advance(14000);
  expect(api.board).toHaveBeenCalledTimes(2);
  expect(api.prices).toHaveBeenCalledTimes(1);
  rerender({visible:false,chartOpen:false,source:undefined});
  await advance(60000);
  expect(api.board).toHaveBeenCalledTimes(2);
});

it("uses visible broker rows for prices even with a leaders-only shortlist", async () => {
  vi.mocked(api.board).mockResolvedValue({ ...board(1),
    rows: Array.from({length: 7}, (_, i) => ({ ...board(i + 1).rows[0], provider_rank: i + 1 })) });
  const { result } = mount(true);
  await advance(1);
  act(() => result.current.applyFilters({source: "leaders"}));
  expect(result.current.visibleRows).toHaveLength(0);
  expect(result.current.scanner.rows).toHaveLength(5);
  expect(vi.mocked(api.prices).mock.calls[0][0]).toEqual([1, 2, 3, 4, 5]);
  act(() => result.current.scanner.setPage(1));
  expect(vi.mocked(api.prices).mock.calls.slice(-1)[0][0]).toEqual([6, 7]);
});

it("flags aged membership even if the next board request is still in flight", async () => {
  vi.mocked(api.board).mockResolvedValueOnce(board(1)).mockImplementation(() => new Promise(() => {}));
  const {result} = mount();
  await advance(1);
  await advance(40000);
  expect(result.current.feedStatus).toBe("stale");
});

it("maintains per-row provenance across 10 minutes of scans with zero incremental requests from comparison", async () => {
  let snapSeq = 1;
  let rulesRev = "r1";
  const makeMatchedEv = (conid: number, symbol: string, sectorEtf: string, rs: number) => ({
    conid, symbol, sector_etf: sectorEtf, sector_source: "ibkr", rs_percentile: rs,
    analysis: {
      conid, source: "tws", coverage: { daily: 100, weekly: 50, rs: "top_30_only", ath: "verified" },
      indicators: {},
      playbooks: [{ id: "bo" as const, match: true, rules: [{ rule: "close_above_base_high", value: 102, required: 100, pass: true, coverage: "known" }] }],
    },
    daily_as_of: "2026-12-12", intraday_as_of: null, valid_until: stamp(120_000),
    avg_dollar_volume_20d: 20_000_000, range_pct: 2, session_dollar_volume: 10_000_000,
    filter_state: "verified" as const, filter_reasons: [], chart: [], quality: "complete" as const, missing: [],
  });

  vi.mocked(sectorRotationApi.strip).mockResolvedValue([
    { symbol: "XLK", name: "Tech", conid: 10, rs_1w: 3.2, rs_1m: 4, rs_3m: 5, rs_intraday: 0.4, ret_1w: 4, ret_1m: 5, ret_3m: 6, ret_intraday: 0.5, coverage: "available", session_date: "2026-12-12" },
    { symbol: "XLE", name: "Energy", conid: 11, rs_1w: 1.4, rs_1m: 2, rs_3m: 3, rs_intraday: 0.2, ret_1w: 2, ret_1m: 3, ret_3m: 4, ret_intraday: 0.2, coverage: "available", session_date: "2026-12-12" },
  ]);
  vi.mocked(api.board).mockImplementation(async () => ({
    connection_id: "session", snapshot_id: `snap-${snapSeq++}`, preset_id: "top_gainers",
    source_as_of: stamp(), served_at: stamp(), state: "fresh", cached: false, note: null,
    rows: [
      { conid: 1, symbol: "ALFA", company_name: null, provider_rank: 1, scan_value: null },
      { conid: 2, symbol: "BRVO", company_name: null, provider_rank: 2, scan_value: null },
    ],
  }));
  vi.mocked(api.evidence).mockImplementation(async (req) => ({
    connection_id: req.connection_id, snapshot_id: req.snapshot_id ?? null, checked_at: stamp(),
    session_date: "2026-12-12", posture: "healthy", rules_revision: rulesRev, leader_revision: "rs-1",
    items: req.conids.map((id) => makeMatchedEv(id, id === 1 ? "ALFA" : "BRVO", id === 1 ? "XLK" : "XLE", id === 1 ? 91 : 97)),
    errors: [],
  }));
  vi.mocked(api.prices).mockImplementation(async (ids) => ({
    connection_id: "session", served_at: stamp(),
    items: ids.map((id) => ({
      conid: id, last: id === 1 ? 102.4 : 100.4, prior_close: 100, high: 103, low: 99,
      volume: 1e6, received_at: stamp(), valid_until: stamp(5000), state: "live" as const, market_data_type: "live",
    })),
  }));

  const makeMarket = (connectionId: string) =>
    ({ connection: "connected", connectionId, assessment: { data: { posture: "healthy" } } }) as IdeasMarket;

  const requestCounts = () => [api.board, api.evidence, api.prices].map(fn => vi.mocked(fn).mock.calls.length);
  const wrap = () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } });
    return ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  };
  const start = Date.now();
  const baseline = renderHook(
    () => useIdeasDiscovery({ visible: true, chartOpen: false, market: makeMarket("session"), pool: undefined }),
    { wrapper: wrap() },
  );
  await advance(300);
  for (let i = 0; i < 30; i++) await advance(20_000);
  const expected = requestCounts();
  expect(expected.every(count => count > 1)).toBe(true);
  baseline.unmount();
  vi.clearAllMocks();
  vi.setSystemTime(start);
  snapSeq = 1;

  const { result, rerender } = renderHook(
    ({ connId }) => {
      const discovery = useIdeasDiscovery({ visible: true, chartOpen: false, market: makeMarket(connId), pool: undefined });
      const comparison = useSetupComparison(discovery);
      return { discovery, comparison };
    },
    {
      initialProps: { connId: "session" },
      wrapper: wrap(),
    },
  );

  await advance(300);
  expect(result.current.discovery.metadataByConid.size).toBe(2);
  expect(result.current.comparison.canExpand).toBe(true);
  expect(result.current.comparison.compareCount).toBe(2);

  const beforeExpand = {
    board: vi.mocked(api.board).mock.calls.length,
    evidence: vi.mocked(api.evidence).mock.calls.length,
    prices: vi.mocked(api.prices).mock.calls.length,
  };
  act(() => result.current.comparison.expand());
  expect(result.current.comparison.expanded).toBe(true);
  expect(result.current.comparison.status).toBe("current");
  expect(vi.mocked(api.board).mock.calls.length).toBe(beforeExpand.board);
  expect(vi.mocked(api.evidence).mock.calls.length).toBe(beforeExpand.evidence);
  expect(vi.mocked(api.prices).mock.calls.length).toBe(beforeExpand.prices);

  // Advance 10 minutes with rotating snapshot IDs -> stays current without churn
  for (let i = 0; i < 30; i += 1) {
    await advance(20_000);
  }
  expect(result.current.comparison.expanded).toBe(true);
  expect(result.current.comparison.status).toBe("current");

  expect(requestCounts()).toEqual(expected);

  // Rules revision changes on next evidence cycle -> flags Evidence changed immediately
  rulesRev = "r2";
  await advance(20_500);
  expect(result.current.comparison.status).toBe("changed");

  // Local refresh recomputes with zero extra requests
  const beforeRefresh = vi.mocked(api.evidence).mock.calls.length;
  act(() => result.current.comparison.refresh());
  expect(result.current.comparison.status).toBe("current");
  expect(vi.mocked(api.evidence).mock.calls.length).toBe(beforeRefresh);

  // Connection switch resets expanded comparison
  await act(async () => { rerender({ connId: "session-2" }); });
  expect(result.current.comparison.expanded).toBe(false);
});

it("waits for initial market history and still loads sectors after assessment failure", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const hook = renderHook((pending: boolean) => useIdeasDiscovery({
    scannerOpen: false, visible: true, chartOpen: false, pool: undefined,
    market: { connection: "connected", connectionId: "session",
      assessment: { isPending: pending, isError: !pending } } as IdeasMarket,
  }), {
    initialProps: true,
    wrapper: ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>,
  });
  await advance(10);
  expect(hook.result.current.sectorsLoading).toBe(true);
  expect(sectorRotationApi.strip).not.toHaveBeenCalled();
  hook.rerender(false);
  await advance(10);
  expect(sectorRotationApi.strip).toHaveBeenCalledTimes(1);
});
