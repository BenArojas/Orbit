import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { agentApi } from "@/services/agentApi";
import type { DiscoveryRow, DiscoveryState } from "@/types/ideasDiscovery";
import type { Evidence } from "@/types/marketScanner";
import type { ChallengeAvailability, ChallengeReply } from "@/types/setupChallenge";
import type { ComparisonState } from "@/types/setupComparison";
import { buildComparison } from "./domain/setupComparison";
import { useSetupChallenge } from "./useSetupChallenge";

const REF_A = "ev_aaaaaaaaaaaaaaaaaaaaaaaaaa";
const REF_B = "ev_bbbbbbbbbbbbbbbbbbbbbbbbbb";
const SEC_REF = "sr_ssssssssssssssssssssssssss";

function makeDeferred<T>() {
  let resolve!: (val: T) => void;
  let reject!: (err: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function makeRow(conid: number, symbol: string, sectorEtf: string, rs: number, ref: string, validUntil: string): DiscoveryRow {
  const ev: Evidence = {
    conid,
    symbol,
    sector_etf: sectorEtf,
    sector_source: "ibkr",
    rs_percentile: rs,
    analysis: {
      conid,
      source: "tws",
      coverage: { daily: 120, weekly: 52, rs: "top_30_only", ath: "verified" },
      indicators: {},
      playbooks: [{ id: "bor", match: true, rules: [] }],
    },
    daily_as_of: "2026-12-12",
    intraday_as_of: null,
    valid_until: validUntil,
    avg_dollar_volume_20d: 20_000_000,
    range_pct: 2.0,
    session_dollar_volume: 15_000_000,
    filter_state: "verified",
    filter_reasons: [],
    chart: [],
    quality: "complete",
    missing: [],
    evidence_ref: ref,
  };
  return {
    candidate: { conid, symbol, name: symbol, fromBroker: true, fromLeaders: true, fromWatchlists: false, lists: [], providerRank: 1, scanValue: "+2%", rsPercentile: rs },
    asCandidate: { conid, symbol, name: symbol, lists: [], leader: true },
    evidence: ev,
    price: null,
    status: "matched",
    primaryPlaybook: "bor",
    matchedPlaybooks: ev.analysis.playbooks,
    nearMiss: null,
    sectorEtf,
    sectorStrength5d: sectorEtf === "XLK" ? 3.2 : 1.4,
    dayChangePct: null,
    errorCode: null,
  };
}

function makeArgs(opts?: {
  nowMs?: number;
  snapshotId?: string;
  refA?: string;
  availability?: ChallengeAvailability | null;
  expanded?: boolean;
  connected?: boolean;
}) {
  const nowMs = opts?.nowMs ?? Date.now();
  const validUntil = new Date(nowMs + 60_000).toISOString();
  const rows = [
    makeRow(101, "ALFA", "XLK", 91, opts?.refA ?? REF_A, validUntil),
    makeRow(102, "BRVO", "XLE", 97, REF_B, validUntil),
  ];
  const discovery = {
    connectionId: "conn-1",
    connected: opts?.connected ?? true,
    filters: {
      preset: "top_gainers",
      hygiene: { min_price: 5, min_avg_dollar_volume: 5_000_000, min_daily_swing_pct: 1.5, limit: 25 },
      source: "all",
      playbook: "all",
      sector: null,
      bucket: "matches",
    },
    board: {
      connection_id: "conn-1",
      snapshot_id: opts?.snapshotId ?? "snap-1",
      preset_id: "top_gainers",
      source_as_of: new Date(nowMs - 5_000).toISOString(),
      served_at: new Date(nowMs - 4_000).toISOString(),
      cached: false,
      state: "fresh",
      note: null,
      rows: rows.map((r, i) => ({ conid: r.candidate.conid, symbol: r.candidate.symbol, company_name: r.candidate.name, provider_rank: i + 1, scan_value: "+2%" })),
    },
    sectors: [
      { symbol: "XLK", name: "Tech", conid: 1, rs_1w: 3.2, rs_1m: 4, rs_3m: 5, rs_intraday: 0.2, ret_1w: 4, ret_1m: 5, ret_3m: 6, ret_intraday: 0.3, session_date: "2026-12-12", coverage: "available", sector_ref: SEC_REF },
      { symbol: "XLE", name: "Energy", conid: 2, rs_1w: 1.4, rs_1m: 2, rs_3m: 3, rs_intraday: 0.1, ret_1w: 2, ret_1m: 3, ret_3m: 4, ret_intraday: 0.1, session_date: "2026-12-12", coverage: "available", sector_ref: SEC_REF },
    ],
    posture: "healthy",
    activePlaybooks: ["bor"],
    rankedVisibleRows: rows,
    selectedRow: rows[0],
    selection: { selectedConid: 101, chosenPlaybook: "bor", droppedRow: null, noLongerMatches: false },
    metadataByConid: new Map(
      rows.map((r) => [
        r.candidate.conid,
        {
          conid: r.candidate.conid,
          connectionId: "conn-1",
          snapshotId: opts?.snapshotId ?? "snap-1",
          checkedAt: new Date(nowMs - 5_000).toISOString(),
          validUntil,
          sessionDate: "2026-12-12",
          dailyAsOf: "2026-12-12",
          intradayAsOf: null,
          posture: "healthy",
          rulesRevision: "rev-1",
          leaderRevision: "rs-1",
        },
      ]),
    ),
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
    nowMs,
  );
  const comparison: ComparisonState = {
    expanded: opts?.expanded ?? true,
    status: activeCase.status,
    activeCase,
    liveCase: activeCase,
    changeReason: null,
    canExpand: activeCase.status === "current",
    compareCount: activeCase.facts.length,
    expand: () => {},
    close: () => {},
    refresh: () => {},
  };
  const availability = opts?.availability === undefined
    ? { provider: "openai" as const, model: "gpt-5.4-mini", capabilityKey: "openai:gpt-5.4-mini" }
    : opts.availability;
  return { discovery, comparison, availability };
}

function reviewedReply(requestId: string, validUntil: string): ChallengeReply {
  return {
    request_id: requestId,
    status: "reviewed",
    valid_until: validUntil,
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
}

describe("useSetupChallenge", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-13T15:00:00Z"));
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it("guards double clicks, aborts on cancel, and ignores late completions", async () => {
    const deferred = makeDeferred<ChallengeReply>();
    let capturedSignal: AbortSignal | undefined;
    let capturedReqId = "";
    const spy = vi.spyOn(agentApi, "challengeComparison").mockImplementation((body, signal) => {
      capturedReqId = body.request_id;
      capturedSignal = signal;
      return deferred.promise;
    });

    const args = makeArgs();
    const { result } = renderHook(() => useSetupChallenge(args.discovery, args.comparison, args.availability));
    expect(result.current.canChallenge).toBe(true);

    act(() => {
      result.current.start();
      result.current.start();
    });
    expect(spy).toHaveBeenCalledTimes(1);
    expect(result.current.state.kind).toBe("pending");

    act(() => {
      result.current.cancel();
    });
    expect(capturedSignal?.aborted).toBe(true);
    expect(result.current.state.kind).toBe("idle");

    // Late completion after cancel must be ignored even if transport ignored abort
    await act(async () => {
      deferred.resolve(reviewedReply(capturedReqId, "2026-12-13T15:05:00Z"));
      await Promise.resolve();
    });
    expect(result.current.state.kind).toBe("idle");
    expect(result.current.highlights).toHaveLength(0);
  });

  it("times out after 8s client budget and clears state on valid_until expiry", async () => {
    const deferred = makeDeferred<ChallengeReply>();
    const spy = vi.spyOn(agentApi, "challengeComparison").mockImplementation(() => deferred.promise);

    const args = makeArgs();
    const { result } = renderHook(() => useSetupChallenge(args.discovery, args.comparison, args.availability));
    act(() => result.current.start());
    act(() => {
      vi.advanceTimersByTime(8_001);
    });
    expect(result.current.state.kind).toBe("unavailable");

    // Now test reviewed expiry
    spy.mockImplementationOnce(async (body) => reviewedReply(body.request_id, "2026-12-13T15:00:15Z"));
    act(() => result.current.dismiss());
    await act(async () => {
      result.current.start();
      await Promise.resolve();
    });
    expect(result.current.reviewed).toBe(true);

    act(() => {
      vi.advanceTimersByTime(10_000);
    });
    expect(result.current.reviewed).toBe(false);
    expect(result.current.state.kind).toBe("idle");
  });

  it("keeps a daily review past a quote refresh without extending evidence validity", async () => {
    const args = makeArgs();
    args.comparison.activeCase.expiresAtMs = Date.now() + 1000;
    const spy = vi.spyOn(agentApi, "challengeComparison").mockImplementation(async body =>
      reviewedReply(body.request_id, "2026-12-13T15:00:20Z"),
    );
    const { result } = renderHook(() => useSetupChallenge(args.discovery, args.comparison, args.availability));
    await act(async () => result.current.start());
    act(() => vi.advanceTimersByTime(1200));
    expect(result.current.reviewed).toBe(true);
    expect(spy).toHaveBeenCalledTimes(1);
    act(() => vi.advanceTimersByTime(19_000));
    expect(result.current.reviewed).toBe(false);
  });

  it("drops a published review on hide and refuses hidden requests", async () => {
    const args = makeArgs();
    const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(false);
    const spy = vi.spyOn(agentApi, "challengeComparison").mockImplementation(async body =>
      reviewedReply(body.request_id, "2026-12-13T15:00:30Z"),
    );
    const { result } = renderHook(() => useSetupChallenge(args.discovery, args.comparison, args.availability));
    await act(async () => result.current.start());
    expect(result.current.reviewed).toBe(true);
    hidden.mockReturnValue(true);
    act(() => { document.dispatchEvent(new Event("visibilitychange")); });
    expect(result.current.reviewed).toBe(false);
    act(() => result.current.start());
    expect(spy).toHaveBeenCalledTimes(1);
  });

  it("recovers when the transport aborts and a caller did not cancel", async () => {
    const args = makeArgs();
    vi.spyOn(agentApi, "challengeComparison").mockRejectedValue(new DOMException("aborted", "AbortError"));
    const { result } = renderHook(() => useSetupChallenge(args.discovery, args.comparison, args.availability));
    await act(async () => result.current.start());
    expect(result.current.state.kind).toBe("unavailable");
  });

  it("retains reviewed finding across benign snapshot_id rotation without sliding deadline", async () => {
    vi.spyOn(agentApi, "challengeComparison").mockImplementation(async (body) =>
      reviewedReply(body.request_id, "2026-12-13T15:00:10Z"),
    );

    const initial = makeArgs({ snapshotId: "snap-1" });
    const { result, rerender } = renderHook(
      (props: ReturnType<typeof makeArgs>) => useSetupChallenge(props.discovery, props.comparison, props.availability),
      { initialProps: initial },
    );

    await act(async () => {
      result.current.start();
      await Promise.resolve();
    });
    expect(result.current.reviewed).toBe(true);

    // Rotate snapshot_id with same facts and refs
    const rotated = makeArgs({ snapshotId: "snap-2", nowMs: Date.now() });
    rerender(rotated);
    expect(result.current.reviewed).toBe(true);

    // Original deadline still fires at +10s
    act(() => {
      vi.advanceTimersByTime(10_001);
    });
    expect(result.current.reviewed).toBe(false);
  });

  it("removes trigger on disabled reply and prevents retry loop on server_changed until fresh refs", async () => {
    const spy = vi.spyOn(agentApi, "challengeComparison");
    spy.mockImplementationOnce(async (body) => ({ request_id: body.request_id, status: "changed" }));

    const initial = makeArgs({ refA: REF_A });
    const { result, rerender } = renderHook(
      (props: ReturnType<typeof makeArgs>) => useSetupChallenge(props.discovery, props.comparison, props.availability),
      { initialProps: initial },
    );

    await act(async () => {
      result.current.start();
      await Promise.resolve();
    });
    expect(result.current.state.kind).toBe("server_changed");
    act(() => result.current.dismiss());
    expect(result.current.canChallenge).toBe(false); // same rejected ref cannot loop

    rerender(makeArgs({ refA: REF_A, snapshotId: "rotated" }));
    expect(result.current.canChallenge).toBe(false);

    // Fresh reference arrives -> re-enabled
    const fresh = makeArgs({ refA: "ev_dddddddddddddddddddddddddd" });
    rerender(fresh);
    expect(result.current.canChallenge).toBe(true);

    // Disabled reply removes trigger for that capability
    spy.mockImplementationOnce(async (body) => ({ request_id: body.request_id, status: "unavailable", code: "disabled" }));
    await act(async () => {
      result.current.start();
      await Promise.resolve();
    });
    expect(result.current.state.kind).toBe("disabled");
    expect(result.current.canChallenge).toBe(false);
  });

  it("invalidates in-flight challenge on hidden page and model change", async () => {
    const deferred = makeDeferred<ChallengeReply>();
    let capturedSignal: AbortSignal | undefined;
    vi.spyOn(agentApi, "challengeComparison").mockImplementation((_body, signal) => {
      capturedSignal = signal;
      return deferred.promise;
    });

    const initial = makeArgs();
    const { result, rerender } = renderHook(
      (props: ReturnType<typeof makeArgs>) => useSetupChallenge(props.discovery, props.comparison, props.availability),
      { initialProps: initial },
    );

    act(() => result.current.start());
    expect(result.current.state.kind).toBe("pending");

    Object.defineProperty(document, "hidden", { configurable: true, value: true });
    act(() => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    expect(capturedSignal?.aborted).toBe(true);
    expect(result.current.state.kind).toBe("idle");
    Object.defineProperty(document, "hidden", { configurable: true, value: false });

    // Start again and switch model -> aborts and clears
    const d2 = makeDeferred<ChallengeReply>();
    let sig2: AbortSignal | undefined;
    vi.spyOn(agentApi, "challengeComparison").mockImplementationOnce((_body, signal) => {
      sig2 = signal;
      return d2.promise;
    });
    act(() => result.current.start());
    expect(result.current.state.kind).toBe("pending");

    rerender(makeArgs({
      availability: { provider: "openai", model: "gpt-5.4", capabilityKey: "openai:gpt-5.4" },
    }));
    expect(sig2?.aborted).toBe(true);
    expect(result.current.state.kind).toBe("idle");
  });
});
