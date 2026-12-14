import { describe, expect, it } from "vitest";
import type { AgentStatus } from "@/types/agent";
import type { DiscoveryRow, DiscoveryState } from "@/types/ideasDiscovery";
import type { Evidence } from "@/types/marketScanner";
import type { ComparisonState } from "@/types/setupComparison";
import { buildComparison } from "./setupComparison";
import {
  bindChallenge,
  challengeAvailability,
  toChallengeRequest,
  verifyChallenge,
} from "./setupChallenge";

const NOW = Date.parse("2026-12-13T15:00:00Z");
const VALID_UNTIL = "2026-12-13T16:00:00Z";
const REF_A = "ev_aaaaaaaaaaaaaaaaaaaaaaaaaa";
const REF_B = "ev_bbbbbbbbbbbbbbbbbbbbbbbbbb";
const REF_C = "ev_cccccccccccccccccccccccccc";
const SEC_REF = "sr_ssssssssssssssssssssssssss";

function makeStatus(overrides?: Partial<AgentStatus>): AgentStatus {
  return {
    settings: {
      share_positions: false,
      memory_level: 0,
      connection: { provider: "openai", model: "gpt-5.4-mini", custom_images: false, custom_tools: false },
    },
    credential: "configured",
    credentials: { openai: "configured", openrouter: "missing", vercel: "missing" },
    supports_images: true,
    supports_tools: true,
    memory: null,
    cli_available: false,
    readiness: {
      effective_model: "gpt-5.4-mini",
      state: "available",
      retirement_date: null,
      replacement_candidate: null,
    },
    comparison_challenge_available: true,
    ...overrides,
  };
}

function makeRow(
  conid: number,
  symbol: string,
  sectorEtf: string | null,
  sectorStrength5d: number | null,
  rs: number | null,
  evidenceRef: string | null,
  sources: { broker?: boolean; leaders?: boolean; watchlists?: boolean } = { broker: true, leaders: true },
): DiscoveryRow {
  const ev: Evidence = {
    conid,
    symbol,
    sector_etf: sectorEtf,
    sector_source: sectorEtf ? "ibkr" : null,
    rs_percentile: rs,
    analysis: {
      conid,
      source: "tws",
      coverage: { daily: 120, weekly: 52, rs: "top_30_only", ath: "verified" },
      indicators: {},
      playbooks: [
        {
          id: "bor",
          match: true,
          rules: [{ rule: "daily_close_holds_level", value: 102.4, required: 100, pass: true, coverage: "known" }],
        },
      ],
    },
    daily_as_of: "2026-12-12",
    intraday_as_of: null,
    valid_until: VALID_UNTIL,
    avg_dollar_volume_20d: 20_000_000,
    range_pct: 2.0,
    session_dollar_volume: 15_000_000,
    filter_state: "verified",
    filter_reasons: [],
    chart: [],
    quality: "complete",
    missing: [],
    evidence_ref: evidenceRef,
  };
  return {
    candidate: {
      conid,
      symbol,
      name: `${symbol} Corp`,
      fromBroker: Boolean(sources.broker),
      fromLeaders: Boolean(sources.leaders),
      fromWatchlists: Boolean(sources.watchlists),
      lists: sources.watchlists ? ["focus"] : [],
      providerRank: 1,
      scanValue: "+2.0%",
      rsPercentile: rs,
    },
    asCandidate: { conid, symbol, name: `${symbol} Corp`, lists: [], leader: Boolean(sources.leaders) },
    evidence: ev,
    price: null,
    status: "matched",
    primaryPlaybook: "bor",
    matchedPlaybooks: ev.analysis.playbooks,
    nearMiss: null,
    sectorEtf,
    sectorStrength5d,
    dayChangePct: null,
    errorCode: null,
  };
}

function makeFixture(opts?: {
  selectedIndex?: number;
  rows?: DiscoveryRow[];
  sectorRef?: string | null;
  secondSectorRef?: string | null;
  source?: DiscoveryState["filters"]["source"];
  includeBoard?: boolean;
}) {
  const rows = opts?.rows ?? [
    makeRow(101, "ALFA", "XLK", 3.2, 91, REF_A),
    makeRow(102, "BRVO", "XLE", 1.4, 97, REF_B),
    makeRow(103, "CHRL", "XLI", 0.6, 88, REF_C),
  ];
  const selectedRow = rows[opts?.selectedIndex ?? 0];
  const sectorRef = opts?.sectorRef === undefined ? SEC_REF : opts.sectorRef;
  const secondRef = opts?.secondSectorRef === undefined ? sectorRef : opts.secondSectorRef;
  const sectors = sectorRef === null
    ? []
    : [
        { symbol: "XLK", name: "Tech", conid: 1, rs_1w: 3.2, rs_1m: 4, rs_3m: 5, rs_intraday: 0.2, ret_1w: 4, ret_1m: 5, ret_3m: 6, ret_intraday: 0.3, session_date: "2026-12-12", coverage: "available" as const, sector_ref: sectorRef },
        { symbol: "XLE", name: "Energy", conid: 2, rs_1w: 1.4, rs_1m: 2, rs_3m: 3, rs_intraday: 0.1, ret_1w: 2, ret_1m: 3, ret_3m: 4, ret_intraday: 0.1, session_date: "2026-12-12", coverage: "available" as const, sector_ref: secondRef },
        { symbol: "XLI", name: "Ind", conid: 3, rs_1w: 0.6, rs_1m: 1, rs_3m: 2, rs_intraday: 0.1, ret_1w: 1, ret_1m: 2, ret_3m: 3, ret_intraday: 0.1, session_date: "2026-12-12", coverage: "available" as const, sector_ref: sectorRef },
      ];
  const metadataByConid = new Map(
    rows.map((r) => [
      r.candidate.conid,
      {
        conid: r.candidate.conid,
        connectionId: "conn-1",
        snapshotId: "snap-1",
        checkedAt: "2026-12-13T14:59:00Z",
        validUntil: VALID_UNTIL,
        sessionDate: "2026-12-12",
        dailyAsOf: "2026-12-12",
        intradayAsOf: null,
        posture: "healthy",
        rulesRevision: "rev-1",
        leaderRevision: "rs-1",
      },
    ]),
  );
  const discovery = {
    connectionId: "conn-1",
    connected: true,
    filters: {
      preset: "top_gainers",
      hygiene: { min_price: 5, min_avg_dollar_volume: 5_000_000, min_daily_swing_pct: 1.5, limit: 25 },
      source: opts?.source ?? "all",
      playbook: "all",
      sector: null,
      bucket: "matches",
    },
    board: opts?.includeBoard === false
      ? null
      : {
          connection_id: "conn-1",
          snapshot_id: "snap-1",
          preset_id: "top_gainers",
          source_as_of: "2026-12-13T14:59:50Z",
          served_at: "2026-12-13T14:59:51Z",
          cached: false,
          state: "fresh",
          note: null,
          rows: rows.map((r, i) => ({
            conid: r.candidate.conid,
            symbol: r.candidate.symbol,
            company_name: r.candidate.name,
            provider_rank: i + 1,
            scan_value: "+2.0%",
          })),
        },
    sectors,
    posture: "healthy",
    activePlaybooks: ["bor"],
    rankedVisibleRows: rows,
    selectedRow,
    selection: { selectedConid: selectedRow.candidate.conid, chosenPlaybook: "bor", droppedRow: null, noLongerMatches: false },
    metadataByConid,
    leaderRevision: "rs-1",
  } as unknown as DiscoveryState;

  const activeCase = buildComparison(
    {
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
    },
    NOW,
  );
  const comparison: ComparisonState = {
    expanded: true,
    status: activeCase.status,
    activeCase,
    liveCase: activeCase,
    changeReason: null,
    canExpand: activeCase.status === "current" && activeCase.peers.length > 0,
    compareCount: activeCase.facts.length,
    expand: () => {},
    close: () => {},
    refresh: () => {},
  };
  return { discovery, comparison, availability: challengeAvailability(makeStatus())! };
}

describe("challengeAvailability", () => {
  it("stays closed when comparison_challenge_available is missing or false", () => {
    expect(challengeAvailability(undefined)).toBeNull();
    expect(challengeAvailability(makeStatus({ comparison_challenge_available: undefined }))).toBeNull();
    expect(challengeAvailability(makeStatus({ comparison_challenge_available: false }))).toBeNull();
  });

  it("requires configured credential and available known effective_model", () => {
    expect(challengeAvailability(makeStatus({ credential: "missing" }))).toBeNull();
    expect(challengeAvailability(makeStatus({
      readiness: { effective_model: "gpt-5.4-mini", state: "unavailable", retirement_date: null, replacement_candidate: null },
    }))).toBeNull();
    expect(challengeAvailability(makeStatus({ readiness: null }))).toBeNull();
    const mismatch = makeStatus();
    mismatch.settings.connection.model = "other-model";
    expect(challengeAvailability(mismatch)).toBeNull();
    expect(challengeAvailability(makeStatus())).toEqual({
      provider: "openai",
      model: "gpt-5.4-mini",
      capabilityKey: "openai:gpt-5.4-mini",
    });
  });
});

describe("bindChallenge and toChallengeRequest", () => {
  it("builds exact schema request with selected always A and peers in peer array order", () => {
    const { discovery, comparison, availability } = makeFixture({ selectedIndex: 1 }); // BRVO selected
    const binding = bindChallenge(discovery, comparison, availability, NOW);
    expect(binding).not.toBeNull();
    expect(binding!.candidates.map((c) => [c.alias, c.symbol])).toEqual([
      ["A", "BRVO"],
      ["B", "ALFA"],
      ["C", "CHRL"],
    ]);
    const reqId = "11111111-2222-4333-8444-555555555555";
    const req = toChallengeRequest(binding!, reqId);
    expect(Object.keys(req).sort()).toEqual(["expected_model", "expected_provider", "request_id", "selection"]);
    expect(Object.keys(req.selection).sort()).toEqual([
      "connection_id", "peer_refs", "playbook_id", "sector_ref", "selected_ref", "snapshot_id", "source",
    ]);
    expect(req.selection.selected_ref).toBe(REF_B);
    expect(req.selection.peer_refs).toEqual([REF_A, REF_C]);
    const json = JSON.stringify(req);
    expect(json).not.toContain("ALFA");
    expect(json).not.toContain("BRVO");
    expect(json).not.toContain("102.4");
  });

  it("rejects missing, duplicate, or conflicting sector/row refs and allows omitted strip for RS-only", () => {
    const conflict = makeFixture({ secondSectorRef: "sr_tttttttttttttttttttttttttt" });
    expect(bindChallenge(conflict.discovery, conflict.comparison, conflict.availability, NOW)).toBeNull();

    const dupRef = makeFixture({
      rows: [
        makeRow(101, "ALFA", "XLK", 3.2, 91, REF_A),
        makeRow(102, "BRVO", "XLE", 1.4, 97, REF_A),
      ],
    });
    expect(bindChallenge(dupRef.discovery, dupRef.comparison, dupRef.availability, NOW)).toBeNull();

    const rsOnly = makeFixture({ sectorRef: null });
    const rsBound = bindChallenge(rsOnly.discovery, rsOnly.comparison, rsOnly.availability, NOW);
    expect(rsBound).not.toBeNull();
    expect(rsBound!.sectorRef).toBeNull();
  });

  it("enforces broker board membership when broker-dependent and allows null snapshot_id for independent rows", () => {
    const brokerNoBoard = makeFixture({ source: "broker", includeBoard: false });
    expect(bindChallenge(brokerNoBoard.discovery, brokerNoBoard.comparison, brokerNoBoard.availability, NOW)).toBeNull();

    const indepNoBoard = makeFixture({
      source: "leaders",
      includeBoard: false,
      rows: [
        makeRow(101, "ALFA", "XLK", 3.2, 91, REF_A, { leaders: true }),
        makeRow(102, "BRVO", "XLE", 1.4, 97, REF_B, { leaders: true }),
      ],
    });
    const bound = bindChallenge(indepNoBoard.discovery, indepNoBoard.comparison, indepNoBoard.availability, NOW);
    expect(bound).not.toBeNull();
    expect(bound!.snapshotId).toBeNull();
  });
});

describe("verifyChallenge", () => {
  const reqId = "11111111-2222-4333-8444-555555555555";

  it("verifies required ALFA vs BRVO RS objection and sector counterpoint with exact highlights", () => {
    const { discovery, comparison, availability } = makeFixture({ selectedIndex: 0 });
    const binding = bindChallenge(discovery, comparison, availability, NOW)!;
    const state = verifyChallenge(
      {
        request_id: reqId,
        status: "reviewed",
        valid_until: VALID_UNTIL,
        finding: {
          objection_code: "peer_rs_stronger",
          selected_alias: "A",
          peer_alias: "B",
          supporting_fact_ids: ["rs_greater:B:A"],
          counterpoint_fact_id: "sector_excess_greater:A:B",
          recheck_code: "recheck_next_published_rs_update",
          limitations: [],
        },
      },
      binding,
      reqId,
      NOW,
    );
    expect(state.kind).toBe("reviewed");
    if (state.kind !== "reviewed") return;
    expect(state.view.title).toBe("BRVO has stronger stock RS");
    expect(state.view.leadText).toBe("97 vs 91");
    expect(state.view.counterpointText).toBe("ALFA’s sector leads by 1.8 pp over five sessions.");
    expect(state.view.recheckText).toBe("Does BRVO still lead when RS updates?");
    expect(state.view.highlights).toEqual([
      { conid: 102, factor: "rs", tone: "objection", label: "Peer advantage in Agent challenge" },
      { conid: 101, factor: "sector", tone: "counterpoint", label: "Selected stock counterpoint in Agent challenge" },
    ]);
  });

  it("verifies selected BRVO (non-leading) with ALFA sector objection and BRVO RS counterpoint", () => {
    const { discovery, comparison, availability } = makeFixture({ selectedIndex: 1 });
    const binding = bindChallenge(discovery, comparison, availability, NOW)!;
    const state = verifyChallenge(
      {
        request_id: reqId,
        status: "reviewed",
        valid_until: VALID_UNTIL,
        finding: {
          objection_code: "peer_sector_stronger",
          selected_alias: "A",
          peer_alias: "B",
          supporting_fact_ids: ["sector_excess_greater:B:A"],
          counterpoint_fact_id: "rs_greater:A:B",
          recheck_code: "recheck_next_completed_sector_session",
          limitations: [],
        },
      },
      binding,
      reqId,
      NOW,
    );
    expect(state.kind).toBe("reviewed");
    if (state.kind !== "reviewed") return;
    expect(state.view.title).toBe("ALFA has stronger 5D sector excess");
    expect(state.view.leadText).toBe("+3.2 pp vs +1.4 pp");
    expect(state.view.counterpointText).toBe("BRVO leads on published RS (97 vs 91).");
    expect(state.view.recheckText).toBe("Does ALFA’s sector still lead after the next completed session?");
    expect(state.view.highlights.map((h) => [h.conid, h.factor, h.tone])).toEqual([
      [101, "sector", "objection"],
      [102, "rs", "counterpoint"],
    ]);
  });

  it("handles true zero, tiny differences without 0.0 pp, and omitted counterpoints", () => {
    const fixture = makeFixture({
      rows: [
        makeRow(101, "ALFA", "XLK", 0.02, 90, REF_A),
        makeRow(102, "BRVO", "XLE", 0.0, 95, REF_B),
      ],
    });
    // Adjust sector strip to match 0.02 and 0.0
    fixture.discovery.sectors[0].rs_1w = 0.02;
    fixture.discovery.sectors[1].rs_1w = 0.0;
    const activeCase = buildComparison(
      {
        connected: fixture.discovery.connected,
        connectionId: fixture.discovery.connectionId,
        board: fixture.discovery.board,
        filters: fixture.discovery.filters,
        posture: fixture.discovery.posture,
        activePlaybooks: fixture.discovery.activePlaybooks,
        sectors: fixture.discovery.sectors,
        rankedVisibleRows: fixture.discovery.rankedVisibleRows,
        selectedRow: fixture.discovery.selectedRow,
        selection: fixture.discovery.selection,
        metadataByConid: fixture.discovery.metadataByConid,
        leaderRevision: fixture.discovery.leaderRevision,
      },
      NOW,
    );
    const binding = bindChallenge(fixture.discovery, { ...fixture.comparison, activeCase, liveCase: activeCase }, fixture.availability, NOW)!;

    const tinyLead = verifyChallenge(
      {
        request_id: reqId,
        status: "reviewed",
        valid_until: VALID_UNTIL,
        finding: {
          objection_code: "peer_rs_stronger",
          selected_alias: "A",
          peer_alias: "B",
          supporting_fact_ids: ["rs_greater:B:A"],
          counterpoint_fact_id: "sector_excess_greater:A:B",
          recheck_code: "recheck_next_published_rs_update",
          limitations: [],
        },
      },
      binding,
      reqId,
      NOW,
    );
    expect(tinyLead.kind).toBe("reviewed");
    if (tinyLead.kind === "reviewed") {
      expect(tinyLead.view.counterpointText).toContain("less than 0.1 pp");
      expect(tinyLead.view.counterpointText).not.toContain("0.0 pp");
    }

    const noCp = verifyChallenge(
      {
        request_id: reqId,
        status: "reviewed",
        valid_until: VALID_UNTIL,
        finding: {
          objection_code: "peer_rs_stronger",
          selected_alias: "A",
          peer_alias: "B",
          supporting_fact_ids: ["rs_greater:B:A"],
          counterpoint_fact_id: null,
          recheck_code: "recheck_next_published_rs_update",
          limitations: [],
        },
      },
      binding,
      reqId,
      NOW,
    );
    expect(noCp.kind).toBe("reviewed");
    if (noCp.kind === "reviewed") {
      expect(noCp.view.counterpointText).toBeNull();
      expect(noCp.view.highlights).toHaveLength(1);
    }
  });

  it("rejects wrong direction, ties, mismatched recheck, extra fields, expired validity, and bad request_id", () => {
    const { discovery, comparison, availability } = makeFixture({ selectedIndex: 0 });
    const binding = bindChallenge(discovery, comparison, availability, NOW)!;

    const validBase = {
      request_id: reqId,
      status: "reviewed",
      valid_until: VALID_UNTIL,
      finding: {
        objection_code: "peer_rs_stronger",
        selected_alias: "A",
        peer_alias: "B",
        supporting_fact_ids: ["rs_greater:B:A"],
        counterpoint_fact_id: "sector_excess_greater:A:B",
        recheck_code: "recheck_next_published_rs_update",
        limitations: [],
      },
    };

    for (const value of ["2099", "2027-02-30T10:00:00Z", "2027-01-01", "2027-01-01T10:00:00"]) {
      expect(verifyChallenge({ ...validBase, valid_until: value }, binding, reqId, NOW).kind).toBe("unavailable");
    }

    // Wrong request_id
    expect(verifyChallenge({ ...validBase, request_id: "other" }, binding, reqId, NOW).kind).toBe("unavailable");
    // Extra field
    expect(verifyChallenge({ ...validBase, extra: true }, binding, reqId, NOW).kind).toBe("unavailable");
    // Expired valid_until
    expect(verifyChallenge({ ...validBase, valid_until: "2026-12-13T14:59:59Z" }, binding, reqId, NOW).kind).toBe("unavailable");
    // Mismatched recheck
    expect(verifyChallenge({
      ...validBase,
      finding: { ...validBase.finding, recheck_code: "recheck_next_completed_sector_session" },
    }, binding, reqId, NOW).kind).toBe("unavailable");
    // Reversed numeric direction (C has RS 88 < A 91)
    expect(verifyChallenge({
      ...validBase,
      finding: {
        ...validBase.finding,
        peer_alias: "C",
        supporting_fact_ids: ["rs_greater:C:A"],
        counterpoint_fact_id: null,
      },
    }, binding, reqId, NOW).kind).toBe("unavailable");
    // Cross-peer counterpoint
    expect(verifyChallenge({
      ...validBase,
      finding: { ...validBase.finding, counterpoint_fact_id: "sector_excess_greater:A:C" },
    }, binding, reqId, NOW).kind).toBe("unavailable");
  });

  it("maps abstained, changed, disabled, and unavailable replies", () => {
    const { discovery, comparison, availability } = makeFixture();
    const binding = bindChallenge(discovery, comparison, availability, NOW)!;

    const abs = verifyChallenge({ request_id: reqId, status: "abstained", reason: "model_abstained", limitations: [] }, binding, reqId, NOW);
    expect(abs.kind).toBe("abstained");

    const contradicted = { request_id: reqId, status: "abstained", reason: "no_supported_objection", limitations: [] };
    expect(verifyChallenge(contradicted, binding, reqId, NOW).kind).toBe("unavailable");
    const limited = { ...contradicted, limitations: [{ code: "rs_snapshot_unavailable", alias: null }] };
    expect(verifyChallenge(limited, binding, reqId, NOW).kind).toBe("abstained");
    const chg = verifyChallenge({ request_id: reqId, status: "changed" }, binding, reqId, NOW);
    expect(chg.kind).toBe("server_changed");

    const dis = verifyChallenge({ request_id: reqId, status: "unavailable", code: "disabled" }, binding, reqId, NOW);
    expect(dis.kind).toBe("disabled");

    const unav = verifyChallenge({ request_id: reqId, status: "unavailable", code: "timeout" }, binding, reqId, NOW);
    expect(unav.kind).toBe("unavailable");
  });
});
