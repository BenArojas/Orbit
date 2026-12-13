import { act, cleanup, renderHook } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { marketScannerApi as api } from "@/services/marketScannerApi";
import { sectorRotationApi } from "@/services/sectorRotationApi";
import type { BoardSnapshot, EvidenceBatch, PriceBatch } from "@/types/marketScanner";
import { ideasApi, type Playbooks } from "./api";
import { useIdeasDiscovery } from "./useIdeasDiscovery";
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
function mount(scannerOpen = false) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } });
  const market = { connection: "connected", connectionId: "session",
    assessment: { data: { posture: "healthy" } } } as IdeasMarket;
  const hook = renderHook(({visible, chartOpen}) => useIdeasDiscovery({scannerOpen, visible, chartOpen, market, pool: undefined}), {
    initialProps: {visible:true, chartOpen:false},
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

it("evaluates replacements in same-size scans and retries paced errors only when due",async()=>{
  vi.mocked(api.board).mockResolvedValueOnce(board(1)).mockResolvedValue(board(2));
  const {result}=mount();
  await advance(0);
  await advance(4900);
  expect(result.current.coverage).toMatchObject({ failed: 1, checked: 0, missing: 0 });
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

it("doesn't overlap slow price reads, and suspends enrichment while keeping chart scans",async()=>{
  const {rerender}=mount();
  await advance(0);
  await advance(7000);
  expect(api.prices).toHaveBeenCalledTimes(1);
  rerender({visible:true,chartOpen:true});
  await advance(14000);
  expect(api.board).toHaveBeenCalledTimes(2);
  expect(api.prices).toHaveBeenCalledTimes(1);
  rerender({visible:false,chartOpen:false});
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
  expect(result.current.scanner.rows).toHaveLength(6);
  expect(vi.mocked(api.prices).mock.calls[0][0]).toEqual([1, 2, 3, 4, 5, 6]);
  act(() => result.current.scanner.setPage(1));
  expect(vi.mocked(api.prices).mock.calls.slice(-1)[0][0]).toEqual([7]);
});

it("flags aged membership even if the next board request is still in flight", async () => {
  vi.mocked(api.board).mockResolvedValueOnce(board(1)).mockImplementation(() => new Promise(() => {}));
  const {result} = mount();
  await advance(1);
  await advance(40000);
  expect(result.current.feedStatus).toBe("stale");
});
