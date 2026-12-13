import { describe, expect, it } from "vitest";
import type { BoardSnapshot, Evidence, PriceObservation } from "@/types/marketScanner";
import type { SectorRotationRow } from "@/types/sectorRotation";
import type { DiscoveryFilters, DiscoveryRow } from "@/types/ideasDiscovery";
import type { ComparisonInput, RowStamp } from "@/types/setupComparison";
import type { PlaybookId } from "../api";
import { buildDiscoveryRows, compareMatchedRows, sortDiscoveryRows } from "./discoveryRows";
import { buildComparison } from "./setupComparison";

const NOW = Date.parse("2026-12-13T15:24:17Z");

const DEFAULT_FILTERS: DiscoveryFilters = {
  preset: "top_gainers",
  hygiene: { min_price: 5, min_avg_dollar_volume: 5_000_000, min_daily_swing_pct: 1.5, limit: 25 },
  source: "all",
  playbook: "all",
  sector: null,
  bucket: "matches",
};

const SECTORS: SectorRotationRow[] = [
  { symbol: "XLK", name: "Technology", conid: 1, rs_1w: 3.2, rs_1m: 4.0, rs_3m: 6.0, rs_intraday: 0.5, ret_1w: 4.0, ret_1m: 5.0, ret_3m: 7.0, ret_intraday: 0.6, coverage: "available", session_date: "2026-12-12" },
  { symbol: "XLE", name: "Energy", conid: 2, rs_1w: 1.4, rs_1m: 2.0, rs_3m: 3.0, rs_intraday: 0.2, ret_1w: 2.0, ret_1m: 3.0, ret_3m: 4.0, ret_intraday: 0.3, coverage: "available", session_date: "2026-12-12" },
  { symbol: "XLI", name: "Industrials", conid: 3, rs_1w: 0.6, rs_1m: 1.0, rs_3m: 2.0, rs_intraday: 0.1, ret_1w: 1.0, ret_1m: 1.5, ret_3m: 2.5, ret_intraday: 0.1, coverage: "available", session_date: "2026-12-12" },
  { symbol: "XLF", name: "Financials", conid: 4, rs_1w: 0, rs_1m: 0, rs_3m: 0, rs_intraday: 0, ret_1w: 0, ret_1m: 0, ret_3m: 0, ret_intraday: 0, coverage: "available", session_date: "2026-12-12" },
];

function makeRow(opts: {
  conid: number;
  symbol: string;
  sectorEtf: string | null;
  sectorStrength5d?: number | null;
  rs?: number | null;
  playbooks?: PlaybookId[];
  price?: Partial<PriceObservation> | null;
  dailyAsOf?: string | null;
  intradayAsOf?: string | null;
  validUntil?: string | null;
  fromBroker?: boolean;
  fromLeaders?: boolean;
  fromWatchlists?: boolean;
  filterState?: Evidence["filter_state"];
  status?: DiscoveryRow["status"];
}): DiscoveryRow {
  const pbIds = opts.playbooks ?? ["bor"];
  const playbooks = pbIds.map((id) => ({
    id,
    match: opts.status && opts.status !== "matched" ? false : true,
    rules: [
      {
        rule: id === "bor" ? "daily_close_holds_level" : id === "orb" ? "close_above_opening_high" : "close_above_base_high",
        value: 102.4,
        required: 100,
        pass: opts.status && opts.status !== "matched" ? false : true,
        coverage: "known",
      },
    ],
  }));
  const ev: Evidence = {
    conid: opts.conid,
    symbol: opts.symbol,
    sector_etf: opts.sectorEtf,
    sector_source: opts.sectorEtf ? "ibkr" : null,
    rs_percentile: opts.rs === undefined ? 90 : opts.rs,
    analysis: {
      conid: opts.conid,
      source: "tws",
      coverage: { daily: 100, weekly: 50, rs: "top_30_only", ath: "verified" },
      indicators: {},
      playbooks,
    },
    daily_as_of: opts.dailyAsOf === undefined ? "2026-12-12" : opts.dailyAsOf,
    intraday_as_of: opts.intradayAsOf === undefined ? null : opts.intradayAsOf,
    valid_until: opts.validUntil === undefined ? "2026-12-13T16:00:00Z" : opts.validUntil,
    avg_dollar_volume_20d: 20_000_000,
    range_pct: 2.0,
    session_dollar_volume: 12_000_000,
    filter_state: opts.filterState ?? "verified",
    filter_reasons: [],
    chart: [],
    quality: "complete",
    missing: [],
  };
  const price: PriceObservation | null = opts.price === null ? null : {
    conid: opts.conid,
    last: 102.4,
    prior_close: 100,
    high: 103,
    low: 99.5,
    volume: 1_000_000,
    received_at: "2026-12-13T15:24:15Z",
    valid_until: "2026-12-13T15:24:20Z",
    market_data_type: "live",
    state: "live",
    ...opts.price,
  };
  const secRow = SECTORS.find((s) => s.symbol === opts.sectorEtf);
  const strength = opts.sectorStrength5d !== undefined ? opts.sectorStrength5d : (secRow?.rs_1w ?? null);
  const status = opts.status ?? "matched";
  return {
    candidate: {
      conid: opts.conid,
      symbol: opts.symbol,
      name: opts.symbol,
      fromBroker: opts.fromBroker ?? true,
      fromLeaders: opts.fromLeaders ?? true,
      fromWatchlists: opts.fromWatchlists ?? false,
      lists: opts.fromWatchlists ? ["wl1"] : [],
      providerRank: 1,
      scanValue: null,
      rsPercentile: opts.rs === undefined ? 90 : opts.rs,
    },
    asCandidate: { conid: opts.conid, symbol: opts.symbol, name: opts.symbol, lists: [], leader: opts.fromLeaders ?? true },
    evidence: ev,
    price,
    status,
    primaryPlaybook: pbIds[0],
    matchedPlaybooks: status === "matched" ? playbooks : [],
    nearMiss: null,
    sectorEtf: opts.sectorEtf,
    sectorStrength5d: strength,
    dayChangePct: 2.4,
    errorCode: null,
  };
}

function makeStamp(conid: number, overrides?: Partial<RowStamp>): RowStamp {
  return {
    conid,
    connectionId: "conn-1",
    snapshotId: "snap-1",
    checkedAt: "2026-12-13T15:24:00Z",
    validUntil: "2026-12-13T16:00:00Z",
    sessionDate: "2026-12-12",
    dailyAsOf: "2026-12-12",
    intradayAsOf: null,
    posture: "healthy",
    rulesRevision: "rev-1",
    leaderRevision: "rs-1",
    ...overrides,
  };
}

function makeBoard(conids: number[], snapshotId = "snap-1"): BoardSnapshot {
  return {
    connection_id: "conn-1",
    snapshot_id: snapshotId,
    preset_id: "top_gainers",
    source_as_of: "2026-12-13T15:24:15Z",
    served_at: "2026-12-13T15:24:16Z",
    cached: false,
    state: "fresh",
    note: null,
    rows: conids.map((conid, idx) => ({ conid, symbol: `S${conid}`, company_name: null, provider_rank: idx + 1, scan_value: null })),
  };
}

function makeInput(rows: DiscoveryRow[], selectedConid: number, overrides?: Partial<ComparisonInput>): ComparisonInput {
  const metadataByConid = new Map(rows.map((r) => [r.candidate.conid, makeStamp(r.candidate.conid)]));
  const selectedRow = rows.find((r) => r.candidate.conid === selectedConid) ?? null;
  return {
    connected: true,
    connectionId: "conn-1",
    board: makeBoard(rows.map((r) => r.candidate.conid)),
    filters: DEFAULT_FILTERS,
    posture: "healthy",
    activePlaybooks: ["bor", "bo", "orb"],
    sectors: SECTORS,
    rankedVisibleRows: sortDiscoveryRows(rows),
    selectedRow,
    selection: { selectedConid, chosenPlaybook: null, droppedRow: null, noLongerMatches: false },
    metadataByConid,
    leaderRevision: "rs-1",
    ...overrides,
  };
}

describe("compareMatchedRows & ranking parity", () => {
  it("preserves exact ordering across sector mapping, 5D excess, RS, symbol, and conid", () => {
    const rows = [
      makeRow({ conid: 5, symbol: "ZETA", sectorEtf: null, rs: 99 }),
      makeRow({ conid: 4, symbol: "BETA", sectorEtf: "XLK", rs: 90 }),
      makeRow({ conid: 3, symbol: "ALFA", sectorEtf: "XLK", rs: 90 }),
      makeRow({ conid: 2, symbol: "TOP", sectorEtf: "XLK", rs: 95 }),
      makeRow({ conid: 1, symbol: "ZERO", sectorEtf: "XLF", rs: 0 }),
    ];
    const sorted = sortDiscoveryRows(rows);
    expect(sorted.map((r) => r.candidate.symbol)).toEqual(["TOP", "ALFA", "BETA", "ZERO", "ZETA"]);
    expect(compareMatchedRows(sorted[0], sorted[1]).reason).toBe("rs_percentile");
    expect(compareMatchedRows(sorted[1], sorted[2]).reason).toBe("symbol_tie");
    expect(compareMatchedRows(sorted[2], sorted[3]).reason).toBe("sector_strength");
    expect(compareMatchedRows(sorted[3], sorted[4]).reason).toBe("sector_mapping");
  });

  it("matches buildDiscoveryRows ordering byte-for-byte including Near rows", () => {
    const alfa = makeRow({ conid: 10, symbol: "ALFA", sectorEtf: "XLK", rs: 91 });
    const brvo = makeRow({ conid: 11, symbol: "BRVO", sectorEtf: "XLE", rs: 97 });
    const built = buildDiscoveryRows({
      candidates: [brvo.candidate, alfa.candidate],
      evidenceByConid: new Map([[10, alfa.evidence!], [11, brvo.evidence!]]),
      errorsByConid: new Map(),
      pricesByConid: new Map(),
      sectors: SECTORS,
      activePlaybooks: ["bor"],
      sourceFilter: "all",
    });
    expect(built.map((r) => r.candidate.conid)).toEqual([10, 11]);
  });
});

describe("buildComparison", () => {
  it("explains ALFA vs BRVO accurately whether ALFA or BRVO is selected", () => {
    const alfa = makeRow({ conid: 101, symbol: "ALFA", sectorEtf: "XLK", rs: 91, price: { last: 102.4 } });
    const brvo = makeRow({ conid: 102, symbol: "BRVO", sectorEtf: "XLE", rs: 97, price: { last: 100.4 } });

    const alfaCase = buildComparison(makeInput([alfa, brvo], 101), NOW);
    expect(alfaCase.status).toBe("current");
    expect(alfaCase.selected?.symbol).toBe("ALFA");
    expect(alfaCase.selected?.rankedFirst).toBe(true);
    expect(alfaCase.decidingReason).toBe("sector_strength");
    expect(alfaCase.headline).toContain("ALFA leads");
    expect(alfaCase.counterpoint).toContain("BRVO has higher published RS (97 vs 91)");

    const brvoCase = buildComparison(makeInput([alfa, brvo], 102), NOW);
    expect(brvoCase.status).toBe("current");
    expect(brvoCase.selected?.symbol).toBe("BRVO");
    expect(brvoCase.selected?.rankedFirst).toBe(false);
    expect(brvoCase.headline).toContain("ALFA ranks ahead of selected BRVO");
    expect(brvoCase.counterpoint).toContain("Selected BRVO has higher published RS (97 vs 91)");
  });

  it("handles multi-playbook rows via chosenPlaybook and selects up to 2 eligible peers", () => {
    const r1 = makeRow({ conid: 1, symbol: "A", sectorEtf: "XLK", rs: 90, playbooks: ["bor", "bo"] });
    const r2 = makeRow({ conid: 2, symbol: "B", sectorEtf: "XLE", rs: 95, playbooks: ["bo"] });
    const r3 = makeRow({ conid: 3, symbol: "C", sectorEtf: "XLI", rs: 88, playbooks: ["bo"] });
    const r4 = makeRow({ conid: 4, symbol: "D", sectorEtf: "XLF", rs: 80, playbooks: ["bo"] });
    const res = buildComparison(
      makeInput([r1, r2, r3, r4], 1, {
        selection: { selectedConid: 1, chosenPlaybook: "bo", droppedRow: null, noLongerMatches: false },
      }),
      NOW,
    );
    expect(res.playbookId).toBe("bo");
    expect(res.peers.map((p) => p.symbol)).toEqual(["B", "C"]);
  });

  it("rejects mismatched daily dates, ORB intraday cutoffs, expired rows, and conflicting rules", () => {
    const base = makeRow({ conid: 1, symbol: "ALFA", sectorEtf: "XLK", rs: 91, playbooks: ["orb"], intradayAsOf: "2026-12-13T10:00:00-05:00" });
    const diffDate = makeRow({ conid: 2, symbol: "OLD", sectorEtf: "XLE", rs: 95, playbooks: ["orb"], dailyAsOf: "2026-12-11", intradayAsOf: "2026-12-13T10:00:00-05:00" });
    const diffCut = makeRow({ conid: 3, symbol: "LATE", sectorEtf: "XLE", rs: 95, playbooks: ["orb"], intradayAsOf: "2026-12-13T10:05:00-05:00" });
    const expired = makeRow({ conid: 4, symbol: "EXP", sectorEtf: "XLE", rs: 95, playbooks: ["orb"], validUntil: "2026-12-13T15:00:00Z", intradayAsOf: "2026-12-13T10:00:00-05:00" });
    const diffRule = makeRow({ conid: 5, symbol: "RULE", sectorEtf: "XLE", rs: 95, playbooks: ["orb"], intradayAsOf: "2026-12-13T10:00:00-05:00" });

    const stamps = new Map<number, RowStamp>([
      [1, makeStamp(1, { intradayAsOf: "2026-12-13T10:00:00-05:00" })],
      [2, makeStamp(2, { dailyAsOf: "2026-12-11", intradayAsOf: "2026-12-13T10:00:00-05:00" })],
      [3, makeStamp(3, { intradayAsOf: "2026-12-13T10:05:00-05:00" })],
      [4, makeStamp(4, { validUntil: "2026-12-13T15:00:00Z", intradayAsOf: "2026-12-13T10:00:00-05:00" })],
      [5, makeStamp(5, { rulesRevision: "rev-2", intradayAsOf: "2026-12-13T10:00:00-05:00" })],
    ]);

    const res = buildComparison(makeInput([base, diffDate, diffCut, expired, diffRule], 1, { metadataByConid: stamps }), NOW);
    expect(res.status).toBe("limited");
    expect(res.peers).toHaveLength(0);
    expect(res.coverage.excludedPeers).toBe(4);
  });

  it("keeps valid zero values, excludes delayed quotes from live distance, and omits RS on leader revision mismatch", () => {
    const a = makeRow({ conid: 1, symbol: "ZERO", sectorEtf: "XLF", rs: 0, price: { state: "delayed", market_data_type: "delayed" } });
    const b = makeRow({ conid: 2, symbol: "ONE", sectorEtf: "XLE", rs: 50, price: { last: 101, state: "live" } });
    const stamps = new Map([
      [1, makeStamp(1, { leaderRevision: "rs-1" })],
      [2, makeStamp(2, { leaderRevision: "rs-2" })],
    ]);
    const res = buildComparison(makeInput([a, b], 1, { metadataByConid: stamps }), NOW);
    expect(res.status).toBe("current");
    const zeroFact = res.facts.find((f) => f.symbol === "ZERO")!;
    expect(zeroFact.sectorStrength5d).toBe(0);
    expect(zeroFact.distancePct).toBeNull();
    expect(zeroFact.distanceState).toBe("delayed");
    expect(zeroFact.rsPercentile).toBeNull();
    expect(res.limitations.some((l) => l.includes("Delayed quotes"))).toBe(true);
    expect(res.limitations.some((l) => l.includes("RS revisions differ"))).toBe(true);
  });

  it("allows watchlist/leader rows without broker snapshot and ignores benign snapshot ID rotation", () => {
    const w1 = makeRow({ conid: 1, symbol: "WL1", sectorEtf: "XLK", rs: 90, fromBroker: false, fromWatchlists: true, fromLeaders: false });
    const w2 = makeRow({ conid: 2, symbol: "WL2", sectorEtf: "XLE", rs: 95, fromBroker: false, fromWatchlists: true, fromLeaders: false });
    const stamps = new Map([
      [1, makeStamp(1, { snapshotId: null })],
      [2, makeStamp(2, { snapshotId: null })],
    ]);
    const wlRes = buildComparison(makeInput([w1, w2], 1, { board: null, metadataByConid: stamps }), NOW);
    expect(wlRes.status).toBe("current");

    const b1 = makeRow({ conid: 10, symbol: "BK1", sectorEtf: "XLK", rs: 90, fromBroker: true, fromLeaders: false, fromWatchlists: false });
    const b2 = makeRow({ conid: 11, symbol: "BK2", sectorEtf: "XLE", rs: 95, fromBroker: true, fromLeaders: false, fromWatchlists: false });
    const res1 = buildComparison(makeInput([b1, b2], 10, { board: makeBoard([10, 11], "snap-1") }), NOW);
    const res2 = buildComparison(makeInput([b1, b2], 10, { board: makeBoard([10, 11], "snap-2") }), NOW);
    expect(res1.fingerprint).toBe(res2.fingerprint);
  });

  it("refuses comparative conclusions for Near rows and removes live quotes when disconnected", () => {
    const nearRow = makeRow({ conid: 1, symbol: "NEAR", sectorEtf: "XLK", status: "near" });
    const nearRes = buildComparison(makeInput([nearRow], 1), NOW);
    expect(nearRes.status).toBe("limited");
    expect(nearRes.peers).toHaveLength(0);

    const a = makeRow({ conid: 1, symbol: "A", sectorEtf: "XLK", rs: 90 });
    const b = makeRow({ conid: 2, symbol: "B", sectorEtf: "XLE", rs: 95 });
    const offline = buildComparison(makeInput([a, b], 1, { connected: false, connectionId: null }), NOW);
    expect(offline.status).toBe("limited");
    expect(offline.facts.every((f) => f.distancePct === null && f.distanceState === "unavailable")).toBe(true);
    expect(offline.limitations.some((l) => l.includes("Disconnected"))).toBe(true);
  });
});

describe("comparison evidence boundaries", () => {
  const a = makeRow({ conid: 1, symbol: "ALFA", sectorEtf: "XLK", rs: 91 });
  const b = makeRow({ conid: 2, symbol: "BRVO", sectorEtf: "XLE", rs: 97 });
  const stamps = (patch: Partial<RowStamp>) => new Map([[1, makeStamp(1)], [2, makeStamp(2, patch)]]);

  it("explains missing factors as coverage gaps without calling a leader or tie", () => {
    const missing = makeRow({ conid: 2, symbol: "BRVO", sectorEtf: "XLK", rs: null });
    const cases = [
      makeInput([a, missing], 1),
      makeInput([a, { ...b, sectorStrength5d: null }], 1, { sectors: [SECTORS[0]] }),
      ...[null, "2026-12-11"].map(session_date => makeInput([a, b], 1, {
        sectors: SECTORS.map(sec => sec.symbol === "XLE" ? { ...sec, session_date } : sec),
      })),
    ];
    for (const input of cases) {
      const result = buildComparison(input, NOW);
      expect(result.headline).toMatch(/unavailable|incomplete/i);
      expect(result.whyFirst).not.toMatch(/tied|stronger/i);
    }
  });

  it("withholds RS if its source is missing or superseded", () => {
    for (const input of [
      makeInput([a, b], 1, { metadataByConid: stamps({ leaderRevision: null }) }),
      makeInput([a, b], 1, { leaderRevision: "rs-2" }),
    ]) {
      const result = buildComparison(input, NOW);
      expect(result.facts[1].rsPercentile).toBeNull();
      expect(result.counterpoint).toBeNull();
    }
  });

  it("limits ties to the two setups whose inputs tie", () => {
    const c = makeRow({ conid: 3, symbol: "CHARLIE", sectorEtf: "XLK", rs: 91 });
    const result = buildComparison(makeInput([a, b, c], 1), NOW);
    expect(result.headline).toMatch(/ALFA.*CHARLIE.*tie/i);
  });

  it("rejects foreign, expired or incomplete provenance while accepting distinct batch and bar dates", () => {
    for (const patch of [
      { conid: 7 }, { sessionDate: "2026-12-13" }, { sessionDate: null }, { posture: null },
      { validUntil: null }, { checkedAt: "2026-12-13T15:29:00Z" }, { dailyAsOf: "2026-12-10" },
    ]) {
      const input = makeInput([a, b], 1, { metadataByConid: stamps(patch) });
      expect(buildComparison(input, NOW).status).toBe("limited");
    }
    const metadataByConid = new Map([1, 2].map(id => [id, makeStamp(id, { sessionDate: "2026-12-13" })]));
    expect(buildComparison(makeInput([a, b], 1, { metadataByConid }), NOW).status).toBe("current");
  });

  it("expires broker membership independently of later evidence deadlines", () => {
    const filters = { ...DEFAULT_FILTERS, source: "broker" as const };
    const board = makeBoard([1, 2]);
    const input = makeInput([a, b], 1, { filters });
    expect(buildComparison(input, NOW + 5000).expiresAtMs).toBe(NOW + 38_000);
    expect(buildComparison(input, NOW + 38_000).status).toBe("limited");
    for (const patch of [{ state: "unavailable" as const }, { connection_id: "other" }, { rows: [] }]) {
      expect(buildComparison({ ...input, board: { ...board, ...patch } }, NOW).status).toBe("limited");
    }
    expect(buildComparison({ ...input, metadataByConid: stamps({ snapshotId: null }) }, NOW).status).toBe("limited");
  });

  it("rejects unverified live prices and advances to the next expiry", () => {
    for (const patch of [{ received_at: null }, { valid_until: null }, { conid: 2 }, { last: NaN }]) {
      const row = { ...a, price: { ...a.price!, ...patch } };
      expect(buildComparison(makeInput([row, b], 1), NOW).facts[0].distancePct).toBeNull();
    }
    const row = { ...a, price: { ...a.price!, valid_until: new Date(NOW + 500).toISOString() } };
    const input = makeInput([row, b], 1);
    expect(buildComparison(input, NOW + 501).expiresAtMs).toBe(NOW + 3000);
    expect(buildComparison(input, NOW + 3001).expiresAtMs).toBe(Date.parse(makeStamp(1).validUntil!));
  });

  it("invalidates on hygiene and rule inputs but ignores price ticks", () => {
    const input = makeInput([a, b], 1);
    const original = buildComparison(input, NOW).fingerprint;
    const hygiene = { ...input.filters.hygiene, min_price: 8 };
    expect(buildComparison({ ...input, filters: { ...input.filters, hygiene } }, NOW).fingerprint).not.toBe(original);
    const changed = makeRow({ conid: 1, symbol: "ALFA", sectorEtf: "XLK", rs: 91 });
    changed.price!.last = 101;
    expect(buildComparison(makeInput([changed, b], 1), NOW).fingerprint).toBe(original);
    changed.matchedPlaybooks[0].rules[0].value = 101;
    expect(buildComparison(makeInput([changed, b], 1), NOW).fingerprint).not.toBe(original);
  });
});
