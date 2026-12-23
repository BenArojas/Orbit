import { describe, expect, it } from "vitest";
import type { BoardSnapshot, Evidence, PriceObservation } from "@/types/marketScanner";
import type { SectorRotationRow } from "@/types/sectorRotation";
import type { CandidatePool } from "../api";
import {
  buildDiscoveryRows,
  computeCoverage,
  DISCOVERY_TRADE_MAX_AGE_MS,
  evidenceSentence,
  filterVisibleRows,
  liveQuoteExpiry,
  mergeCandidates,
  reconcileSelection,
  referenceLevelInfo,
  selectCandidate,
  setupPlaybook,
  summarizeSectors,
} from "./discoveryRows";

function makeEvidence(
  conid: number,
  symbol: string,
  sectorEtf: string | null,
  match: boolean | null,
  opts?: { rs?: number | null; filterState?: Evidence["filter_state"]; nearMiss?: boolean; proximity?: number },
): Evidence {
  return {
    conid,
    symbol,
    sector_etf: sectorEtf,
    sector_source: sectorEtf ? "ibkr" : null,
    rs_percentile: opts?.rs ?? null,
    analysis: {
      conid,
      source: "tws",
      coverage: { daily: 100, weekly: 50, rs: "top_30_only", ath: "verified" },
      indicators: {},
      playbooks: [
        {
          id: "bo",
          match,
          near_miss: opts?.nearMiss ?? false,
          proximity_pct: opts?.proximity ?? null,
          missing_summary: opts?.nearMiss ? "0.8% away from base high." : null,
          rules: [
            { rule: "close_above_base_high", value: 142.08, required: 141.8, pass: match, coverage: match === null ? "unavailable" : "known" },
            { rule: "break_volume_ratio", value: 1.9, required: 1.5, pass: true, coverage: "known" },
          ],
        },
      ],
    },
    daily_as_of: "2026-12-12",
    intraday_as_of: null,
    valid_until: "2026-12-13T16:00:00Z",
    avg_dollar_volume_20d: 18_000_000,
    range_pct: 2.5,
    session_dollar_volume: 15_000_000,
    filter_state: opts?.filterState ?? "verified",
    filter_reasons: [],
    chart: [
      { session: "2026-12-11", open: 140, high: 141.5, low: 139.5, close: 141.2, volume: 100000 },
      { session: "2026-12-12", open: 141.3, high: 142.4, low: 141.0, close: 142.08, volume: 190000 },
    ],
    quality: "complete",
    missing: [],
  };
}

describe("discoveryRows pure domain logic", () => {
  const sectors: SectorRotationRow[] = [
    { symbol: "XLK", name: "Technology", conid: 1, rs_1w: 3.4, rs_1m: 4.1, rs_3m: 6.2, rs_intraday: 0.5, ret_1w: 4.0, ret_1m: 5.0, ret_3m: 8.0, ret_intraday: 0.6, coverage: "available" },
    { symbol: "XLI", name: "Industrials", conid: 2, rs_1w: 2.2, rs_1m: 2.0, rs_3m: 3.1, rs_intraday: 0.2, ret_1w: 2.8, ret_1m: 3.0, ret_3m: 4.0, ret_intraday: 0.3, coverage: "available" },
    { symbol: "XLU", name: "Utilities", conid: 3, rs_1w: null, rs_1m: null, rs_3m: null, rs_intraday: null, ret_1w: null, ret_1m: null, ret_3m: null, ret_intraday: null, coverage: "missing" },
  ];

  it("merges candidates by conid and deduplicates overlapping broker + leader items", () => {
    const pool: CandidatePool = {
      items: [{ conid: 101, symbol: "NVDA", name: "NVIDIA", lists: ["wl1"], leader: true }],
      watchlists: [{ id: "wl1", name: "Focus" }],
      rs: { status: "available", items: [{ conid: 101, symbol: "NVDA", company_name: "NVIDIA", sector: "Technology", raw_strength: 1.4, source_price: 142, avg_volume_50: 40_000_000, source_rank: 1, published_percentile: 96 }] } as CandidatePool["rs"],
    };
    const board: BoardSnapshot = {
      connection_id: "c1", snapshot_id: "s1", preset_id: "top_gainers",
      source_as_of: "2026-12-13T15:24:15Z", served_at: "2026-12-13T15:24:16Z", cached: false, state: "fresh", note: null,
      rows: [
        { conid: 101, symbol: "NVDA", company_name: "NVIDIA", provider_rank: 1, scan_value: "+4.1%" },
        { conid: 102, symbol: "CAT", company_name: "Caterpillar", provider_rank: 2, scan_value: "+2.4%" },
      ],
    };
    const merged = mergeCandidates(pool, board);
    expect(merged).toHaveLength(2);
    const nvda = merged.find((c) => c.conid === 101)!;
    expect(nvda.fromBroker).toBe(true);
    expect(nvda.fromLeaders).toBe(true);
    expect(nvda.fromWatchlists).toBe(true);
    expect(nvda.rsPercentile).toBe(96);
    const stale: CandidatePool = { ...pool, rs: { ...pool.rs, status: "stale" }, items: [
      ...pool.items,
      { ...pool.items[0], conid: 102, symbol: "CAT", lists: [] },
      { ...pool.items[0], conid: 103, symbol: "XYZ", lists: [] },
    ] };
    const active = mergeCandidates(stale, board);
    expect(active).toHaveLength(2);
    expect(active[0]).toMatchObject({ fromWatchlists: true, fromLeaders: false, rsPercentile: null });
    expect(active[1]).toMatchObject({ fromBroker: true, fromLeaders: false, fromWatchlists: false });
    expect(mergeCandidates(stale, null).map(row => row.conid)).toEqual([101]);
    expect(mergeCandidates({ ...stale, rs: pool.rs }, board)).toHaveLength(3);
  });

  it("orders matches by 5D sector strength, then published RS, keeping unclassified last and unverified broker rows out of Matches", () => {
    const candidates = [
      { conid: 1, symbol: "UNCL", name: null, fromBroker: true, fromLeaders: false, fromWatchlists: false, lists: [], providerRank: 1, scanValue: null, rsPercentile: 99 },
      { conid: 2, symbol: "CAT", name: null, fromBroker: true, fromLeaders: false, fromWatchlists: false, lists: [], providerRank: 2, scanValue: null, rsPercentile: 90 },
      { conid: 3, symbol: "NVDA", name: null, fromBroker: true, fromLeaders: true, fromWatchlists: false, lists: [], providerRank: 3, scanValue: null, rsPercentile: 96 },
      { conid: 4, symbol: "AVGO", name: null, fromBroker: true, fromLeaders: true, fromWatchlists: false, lists: [], providerRank: 4, scanValue: null, rsPercentile: 92 },
      { conid: 5, symbol: "MISSING", name: null, fromBroker: true, fromLeaders: false, fromWatchlists: false, lists: [], providerRank: 5, scanValue: null, rsPercentile: null },
    ];
    const evMap = new Map<number, Evidence>([
      [1, makeEvidence(1, "UNCL", null, true, { rs: 99 })],
      [2, makeEvidence(2, "CAT", "XLI", true, { rs: 90 })],
      [3, makeEvidence(3, "NVDA", "XLK", true, { rs: 96 })],
      [4, makeEvidence(4, "AVGO", "XLK", true, { rs: 92 })],
      [5, makeEvidence(5, "MISSING", "XLK", true, { filterState: "missing" })],
    ]);
    const priceMap = new Map<number, PriceObservation>([
      [3, { conid: 3, last: 142.36, prior_close: 142.08, high: 143, low: 141, volume: 1e6, received_at: "2026-12-13T15:24:15Z", valid_until: "2026-12-13T15:24:20Z", market_data_type: "live", state: "live" }],
    ]);

    const rows = buildDiscoveryRows({
      candidates,
      evidenceByConid: evMap,
      errorsByConid: new Map(),
      pricesByConid: priceMap,
      sectors,
      activePlaybooks: ["bo"],
      sourceFilter: "all",
    });

    const matches = filterVisibleRows(rows, { bucket: "matches", sector: null, playbook: "all" });
    expect(matches.map((r) => r.candidate.symbol)).toEqual(["NVDA", "AVGO", "CAT", "UNCL"]);
    expect(rows.find((r) => r.candidate.symbol === "MISSING")?.status).toBe("missing");

    const nvdaRow = matches[0];
    const ref = referenceLevelInfo(nvdaRow, "bo");
    expect(ref?.reference).toBe(141.8);
    expect(ref?.distancePct).toBeCloseTo(0.39, 1);
    expect(evidenceSentence(nvdaRow, "bo")).toContain("142.08");
    expect(evidenceSentence(nvdaRow, "bo")).toContain("1.9×");

    const cov = computeCoverage(candidates, rows);
    expect(cov.matched).toBe(4);
    expect(cov.missing).toBe(1);

    const secSum = summarizeSectors(sectors);
    expect(secSum.ahead).toBe(2);
    expect(secSum.available).toBe(2);
    expect(secSum.missingNames).toEqual(["Utilities"]);
  });

  it("scopes explicit playbooks to a contract and derives defaults anew as rows change", () => {
    const previous = { selectedConid: 1, chosenPlaybook: "orb" as const, droppedRow: null, noLongerMatches: false };
    const selected = selectCandidate(previous, 2);
    expect(selected.chosenPlaybook).toBeNull();
    expect(selectCandidate(previous, 1).chosenPlaybook).toBe("orb");
    const cand = { conid: 2, symbol: "DFSC", name: null, fromBroker: true, fromLeaders: false,
      fromWatchlists: false, lists: [], providerRank: 2, scanValue: null, rsPercentile: null };
    const rows = (ev: Evidence) => buildDiscoveryRows({
      candidates: [cand], evidenceByConid: new Map([[2, ev]]), errorsByConid: new Map(),
      pricesByConid: new Map(), sectors, activePlaybooks: ["bo"], sourceFilter: "all",
    });
    const matched = rows(makeEvidence(2, "DFSC", "XLI", true));
    const automatic = reconcileSelection(selected, matched, matched);
    expect(setupPlaybook(matched[0], automatic)).toBe("bo");
    const filtered = rows(makeEvidence(2, "DFSC", "XLI", null, { filterState: "filtered" }));
    expect(filtered[0]).toMatchObject({ brokerFiltered: true, status: "no_match", primaryPlaybook: null });
    expect(setupPlaybook(filtered[0], { ...automatic, chosenPlaybook: "bo" })).toBeNull();
    const noMatch = rows(makeEvidence(2, "DFSC", "XLI", false));
    expect(setupPlaybook(noMatch[0], reconcileSelection(automatic, noMatch, noMatch))).toBeNull();
    expect(setupPlaybook(noMatch[0], { ...previous, chosenPlaybook: "bo" })).toBeNull();
  });

  it("preserves read-only dropped inspector when selected stock no longer matches", () => {
    const cand = { conid: 3, symbol: "NVDA", name: null, fromBroker: true, fromLeaders: true, fromWatchlists: false, lists: [], providerRank: 1, scanValue: null, rsPercentile: 96 };
    const ev = makeEvidence(3, "NVDA", "XLK", false);
    const allRows = buildDiscoveryRows({
      candidates: [cand],
      evidenceByConid: new Map([[3, ev]]),
      errorsByConid: new Map(),
      pricesByConid: new Map(),
      sectors,
      activePlaybooks: ["bo"],
      sourceFilter: "all",
    });
    const visibleMatches = filterVisibleRows(allRows, { bucket: "matches", sector: null, playbook: "all" });
    const next = reconcileSelection(
      { selectedConid: 3, chosenPlaybook: "bo", droppedRow: null, noLongerMatches: false },
      visibleMatches,
      allRows,
    );
    expect(next.selectedConid).toBe(3);
    expect(next.noLongerMatches).toBe(true);
    expect(next.droppedRow?.candidate.symbol).toBe("NVDA");
  });

  it("honors active-stream 45s discovery trade expiry while respecting shorter server deadlines", () => {
    const now = Date.parse("2026-12-22T15:00:00Z");
    const cand = { conid: 4, symbol: "SKIL", name: null, fromBroker: true, fromLeaders: false,
      fromWatchlists: false, lists: [], providerRank: 1, scanValue: null, rsPercentile: null };
    const makeRow = (validMs: number) => buildDiscoveryRows({
      candidates: [cand], evidenceByConid: new Map(), errorsByConid: new Map(), sectors,
      activePlaybooks: ["bo"], sourceFilter: "all",
      pricesByConid: new Map([[4, {
        conid: 4, last: 6.47, prior_close: 5.26, high: 6.6, low: 5.9, volume: 200_000,
        received_at: new Date(now).toISOString(), valid_until: new Date(now + validMs).toISOString(),
        state: "live", market_data_type: "live",
      }]]),
    })[0];

    const activeRow = makeRow(DISCOVERY_TRADE_MAX_AGE_MS);
    expect(liveQuoteExpiry(activeRow, now + 20_000)).toBe(now + DISCOVERY_TRADE_MAX_AGE_MS);
    expect(liveQuoteExpiry(activeRow, now + DISCOVERY_TRADE_MAX_AGE_MS)).toBeNull();

    const shortRow = makeRow(5_000);
    expect(liveQuoteExpiry(shortRow, now + 4_000)).toBe(now + 5_000);
    expect(liveQuoteExpiry(shortRow, now + 5_000)).toBeNull();
  });

  it("distinguishes ETFs from unclassified equities when filtering by sector", () => {
    const etfCand = { conid: 10, symbol: "SOXS", name: "Direxion Bear", fromBroker: true, fromLeaders: false,
      fromWatchlists: false, lists: [], providerRank: 1, scanValue: null, rsPercentile: null };
    const unkCand = { conid: 11, symbol: "MYST", name: "Mystery Corp", fromBroker: true, fromLeaders: false,
      fromWatchlists: false, lists: [], providerRank: 2, scanValue: null, rsPercentile: null };
    const rows = buildDiscoveryRows({
      candidates: [etfCand, unkCand],
      evidenceByConid: new Map([
        [10, { ...makeEvidence(10, "SOXS", null, true), sector_source: "etf", sector_mapping_status: "etf" }],
        [11, { ...makeEvidence(11, "MYST", null, true), sector_source: null, sector_mapping_status: "unknown" }],
      ]),
      errorsByConid: new Map(),
      pricesByConid: new Map(),
      sectors,
      activePlaybooks: ["bo"],
      sourceFilter: "all",
    });
    expect(rows.find((r) => r.candidate.symbol === "SOXS")?.isEtf).toBe(true);
    expect(rows.find((r) => r.candidate.symbol === "MYST")?.isEtf).toBe(false);
    expect(filterVisibleRows(rows, { bucket: "all", sector: "ETF", playbook: "all" }).map((r) => r.candidate.symbol)).toEqual(["SOXS"]);
    expect(filterVisibleRows(rows, { bucket: "all", sector: "UNCLASSIFIED", playbook: "all" }).map((r) => r.candidate.symbol)).toEqual(["MYST"]);
  });
});
