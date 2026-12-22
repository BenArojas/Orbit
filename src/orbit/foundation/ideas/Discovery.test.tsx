import { StockWatchlistControl } from "./StockWatchlistControl";
import { parallaxApi } from "@/modules/parallax/api";
import { MemoryRouter, Outlet, Route, Routes } from "react-router-dom";
import type { RegisteredReview } from "@/types/agentReview";
import { describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { DiscoveryRow, DiscoveryState } from "@/types/ideasDiscovery";
import type { Evidence, PriceObservation } from "@/types/marketScanner";
import { Setups } from "./Setups";
import { setupReviewSelection } from "./useSetupComparison";
import { LiveScanner } from "./LiveScanner";
import { DiscoveryControls } from "./components/DiscoveryControls";

function makeRow(conid: number, symbol: string, sectorEtf: string, price: number | null, state: PriceObservation["state"] = "live"): DiscoveryRow {
  const ev: Evidence = {
    conid,
    symbol,
    sector_etf: sectorEtf,
    sector_source: "ibkr",
    rs_percentile: 95,
    analysis: {
      conid,
      source: "tws",
      coverage: { daily: 120, weekly: 52, rs: "top_30_only", ath: "verified" },
      indicators: {},
      playbooks: [
        {
          id: "bo",
          match: true,
          rules: [
            { rule: "close_above_base_high", value: 142.08, required: 141.8, pass: true, coverage: "known" },
            { rule: "break_volume_ratio", value: 1.9, required: 1.5, pass: true, coverage: "known" },
          ],
        },
      ],
    },
    daily_as_of: "2026-12-12",
    intraday_as_of: null,
    valid_until: "2099-12-13T16:00:00Z",
    avg_dollar_volume_20d: 25_000_000,
    range_pct: 2.1,
    session_dollar_volume: 19_000_000,
    filter_state: "verified",
    filter_reasons: [],
    chart: [
      { session: "2026-12-11", open: 140.0, high: 141.5, low: 139.5, close: 141.2, volume: 120000 },
      { session: "2026-12-12", open: 141.3, high: 142.5, low: 141.0, close: 142.08, volume: 220000 },
    ],
    quality: "complete",
    missing: [],
  };
  const obs: PriceObservation | null = price !== null ? {
    conid, last: state === "stale" ? null : price, prior_close: 141.8, high: 143, low: 141, volume: 1e6,
    received_at: "2026-12-13T15:24:15Z", valid_until: "2026-12-13T15:24:20Z", market_data_type: "live", state,
  } : null;
  return {
    candidate: {
      conid, symbol, name: symbol, fromBroker: true, fromLeaders: true, fromWatchlists: false,
      lists: [], providerRank: 1, scanValue: "+3.2%", rsPercentile: 95,
    },
    asCandidate: { conid, symbol, name: symbol, lists: [], leader: true },
    evidence: ev,
    price: obs,
    status: "matched",
    primaryPlaybook: "bo",
    matchedPlaybooks: ev.analysis.playbooks,
    nearMiss: null,
    sectorEtf,
    sectorStrength5d: sectorEtf === "XLI" ? 2.2 : 3.4,
    dayChangePct: state === "live" && price !== null ? 0.39 : null,
    errorCode: null,
  };
}

function makeDiscovery(overrides?: Partial<DiscoveryState>): DiscoveryState {
  const rows = [makeRow(101, "NVDA", "XLK", 142.36), makeRow(102, "CAT", "XLI", 388.9)];
  return {
    connectionId: "conn-1",
    connected: true,
    feedStatus: "rescanning",
    paused: false,
    setPaused: vi.fn(),
    retry: vi.fn(),
    filters: {
      preset: "top_gainers",
      hygiene: { min_price: 5, min_avg_dollar_volume: 5_000_000, min_daily_swing_pct: 1.5, limit: 25 },
      source: "all",
      playbook: "all",
      sector: null,
      bucket: "matches",
    },
    applyFilters: vi.fn(),
    setSector: vi.fn(),
    setBucket: vi.fn(),
    board: {
      connection_id: "conn-1",
      snapshot_id: "snap-1",
      preset_id: "top_gainers",
      source_as_of: "2026-12-13T15:24:15Z",
      served_at: "2026-12-13T15:24:16Z",
      cached: false,
      state: "fresh",
      note: null,
      rows: rows.map((r, idx) => ({
        conid: r.candidate.conid,
        symbol: r.candidate.symbol,
        company_name: r.candidate.name,
        provider_rank: idx + 1,
        scan_value: r.candidate.scanValue,
      })),
    },
    boardError: null,
    sourceAsOf: "2026-12-13T15:24:15Z",
    lastCheckedAt: "2026-12-13T15:24:16Z",
    sectors: [
      { symbol: "XLK", name: "Technology", conid: 1, rs_1w: 3.4, rs_1m: 4.0, rs_3m: 6.0, rs_intraday: 0.5, ret_1w: 4.0, ret_1m: 5.0, ret_3m: 7.0, ret_intraday: 0.6, coverage: "available", session_date: "2026-12-12" },
      { symbol: "XLI", name: "Industrials", conid: 2, rs_1w: 2.2, rs_1m: 2.0, rs_3m: 3.0, rs_intraday: 0.2, ret_1w: 2.5, ret_1m: 3.0, ret_3m: 4.0, ret_intraday: 0.3, coverage: "available", session_date: "2026-12-12" },
    ],
    sectorsLoading: false,
    sectorSummary: { ahead: 2, available: 2, total: 2, missingNames: [] },
    posture: "selective",
    activePlaybooks: ["bo", "lpb"],
    scanner: { rows, page: 0, pages: 1, count: rows.length, checked: rows.length, setPage: vi.fn() },
    allRows: rows,
    rankedVisibleRows: rows,
    visibleRows: rows,
    pageRows: rows,
    metadataByConid: new Map(
      rows.map((r) => [
        r.candidate.conid,
        {
          conid: r.candidate.conid,
          connectionId: "conn-1",
          snapshotId: "snap-1",
          checkedAt: new Date().toISOString(),
          validUntil: "2099-12-13T16:00:00Z",
          sessionDate: "2026-12-12",
          dailyAsOf: "2026-12-12",
          intradayAsOf: null,
          posture: "selective",
          rulesRevision: "rev-1",
          leaderRevision: "rs-1",
        },
      ]),
    ),
    leaderRevision: "rs-1",
    page: 0,
    pageSize: 5,
    totalPages: 1,
    setPage: vi.fn(),
    selection: { selectedConid: 101, chosenPlaybook: "bo", droppedRow: null, noLongerMatches: false },
    selectedRow: rows[0],
    selectConid: vi.fn(),
    setChosenPlaybook: vi.fn(),
    setInspecting: vi.fn(),
    pendingRanking: false,
    acceptRanking: vi.fn(),
    coverage: {
      discovered: 2, checked: 2, matched: 2, near: 0, noMatch: 0, missing: 0,
      pending: 0, filtered: 0, failed: 0, deferred: 0, ineligible: 0, inScope: 2, brokerCount: 2, leaderCount: 2, watchlistCount: 0, deduplicatedCount: 2,
    },
    announcement: "",
    ...overrides,
  };
}

describe("Shortlist A UI (Setups + DiscoveryControls)", () => {
  it("waits for a board before announcing an empty preset", () => {
    const discovery = makeDiscovery();
    const scanner = { ...discovery.scanner, rows: [], count: 0, checked: 0 };
    const view = render(<LiveScanner discovery={{ ...discovery, scanner, board: null }} open={vi.fn()} />);
    expect(screen.getByText(/Loading broker rows/)).toBeVisible();
    expect(screen.queryByText(/No US stocks/)).toBeNull();
    view.rerender(<LiveScanner discovery={{ ...discovery, scanner }} open={vi.fn()} />);
    expect(screen.getByText(/No US stocks/)).toBeVisible();
  });

  it("keeps the filtered preview and Agent handoff free of stale playbook claims", () => {
    const discovery = makeDiscovery();
    const row = discovery.selectedRow!;
    row.brokerFiltered = true;
    row.candidate.fromLeaders = false;
    row.status = "no_match";
    row.primaryPlaybook = null;
    row.matchedPlaybooks = [];
    row.evidence!.filter_state = "filtered";
    row.evidence!.evidence_ref = "filtered-row";
    const request = setupReviewSelection(discovery, row);
    expect(request.selected_ref).toBe("filtered-row");
    expect(request.playbook_id).toBeUndefined();
    expect(request.peer_refs).toEqual([]);
    render(<Setups discovery={discovery} open={vi.fn()} />);
    const preview = screen.getByRole("article", { name: "Selected setup NVDA" });
    expect(within(preview).getByText(/outside your scanner filters/i)).toBeVisible();
    expect(preview.querySelector(".discovery-playbook-badge")).toBeNull();
    expect(screen.getByText("Filtered out")).toBeVisible();
  });

  it("distinguishes missing filter inputs from optional data and broker pacing", () => {
    const discovery = makeDiscovery();
    const row = discovery.allRows[0];
    row.status = "missing";
    row.evidence!.filter_state = "missing";
    row.evidence!.filter_reasons = ["missing_price", "missing_range_pct"];
    row.evidence!.missing = ["quote", "sector_mapping"];
    discovery.coverage.missing = 1;
    discovery.coverage.deferred = 1;
    render(<DiscoveryControls discovery={discovery} variant="banner" />);
    const status = screen.getByRole("status");
    expect(status).toHaveTextContent("1 waiting for broker request capacity");
    expect(status).toHaveTextContent("1 needs a quote");
    expect(status).not.toHaveTextContent(/sector_mapping|missing_price|daily range/);
  });

  it("keeps a quote separate from an absent playbook reference", () => {
    const discovery = makeDiscovery();
    const row = discovery.selectedRow!;
    row.primaryPlaybook = null;
    row.matchedPlaybooks = [];
    row.status = "no_match";
    discovery.selection.chosenPlaybook = null;
    const view = render(<Setups discovery={discovery} open={vi.fn()} />);
    expect(screen.getByText(`$${row.price!.last!.toFixed(2)}`)).toBeTruthy();
    expect(screen.queryByText("Quote unavailable")).toBeNull();
    for (const [state, label] of [["delayed", "Delayed"], ["stale", "Quote stale"], ["missing", "Quote missing"]] as const) {
      row.price = { ...row.price!, state };
      view.rerender(<Setups discovery={{ ...discovery }} open={vi.fn()} />);
      expect(screen.getAllByText(label).length).toBeGreaterThan(0);
    }
    row.price = null;
    view.rerender(<Setups discovery={{ ...discovery }} open={vi.fn()} />);
    expect(screen.getByText("Price pending")).toBeTruthy();
  });

  it("keeps a single stable sector slot and shortlist through loading, failure and recovery", () => {
    const data = makeDiscovery();
    const waiting = { ...data, sectors: [], sectorsLoading: true };
    const view = render(<Setups discovery={waiting} open={vi.fn()} />);
    const strip = screen.getByRole("region", { name: "Sector leadership 5D vs SPY" });
    const heading = screen.getByRole("heading", { name: "Setups" });
    expect(strip.getAttribute("aria-busy")).toBe("true");
    view.rerender(<Setups discovery={{ ...waiting, sectorsLoading: false }} open={vi.fn()} />);
    expect(screen.getByText("Sector data unavailable")).toBeTruthy();
    view.rerender(<Setups discovery={data} open={vi.fn()} />);
    expect(screen.getByRole("region", { name: "Sector leadership 5D vs SPY" })).toBe(strip);
    expect(screen.getByRole("heading", { name: "Setups" })).toBe(heading);
    expect(screen.getByRole("button", { name: /XLI/i })).toBeTruthy();
  });

  it("renders sector tiles, shortlist rows, selected chart preview, and fires local sector filter + Open chart", () => {
    const open = vi.fn();
    const discovery = makeDiscovery();
    render(<Setups discovery={discovery} open={open} />);

    expect(screen.getByText("Sector leadership")).toBeTruthy();
    expect(screen.getByRole("img", { name: /Completed daily candlestick/i })).toBeTruthy();
    expect(screen.getByText(/Close \$142\.08 cleared the base high at \$141\.80/i)).toBeTruthy();

    // Sector tile click triggers local setSector
    fireEvent.click(screen.getByRole("button", { name: /XLI/i }));
    expect(discovery.setSector).toHaveBeenCalledWith("XLI");

    // Keyboard ArrowDown moves selection to next row
    fireEvent.keyDown(screen.getByRole("listbox", { name: "Shortlist setups" }), { key: "ArrowDown" });
    expect(discovery.selectConid).toHaveBeenCalledWith(102);

    // Open chart primary action invokes open with candidate
    fireEvent.click(screen.getByRole("button", { name: "Open chart" }));
    expect(open).toHaveBeenCalledWith(discovery.selectedRow!.asCandidate);
  });

  it("hides live prices when disconnected and keeps Pause/Filters local until Apply", () => {
    const discovery = makeDiscovery({ connected: false, feedStatus: "offline" });
    render(
      <>
        <DiscoveryControls discovery={discovery} variant="header" />
        <DiscoveryControls discovery={discovery} variant="banner" />
        <Setups discovery={discovery} open={vi.fn()} />
      </>,
    );

    expect(screen.getByText(/Disconnected\. Last scan shown for reference/i)).toBeTruthy();
    expect(screen.getByText("Quote unavailable")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /Filters/i }));
    const minPriceInput = screen.getByLabelText(/Min price/i);
    fireEvent.change(minPriceInput, { target: { value: "10" } });
    // Editing input does NOT apply until Apply is clicked
    expect(discovery.applyFilters).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    expect(discovery.applyFilters).toHaveBeenCalledTimes(1);
  });

  it("expands Compare 2 without remounting the preview chart, preserves open details, and restores focus on Escape", () => {
    const nvda = makeRow(101, "NVDA", "XLK", 142.36);
    const cat = makeRow(102, "CAT", "XLI", 388.9);
    cat.sectorStrength5d = 2.2;
    cat.evidence!.rs_percentile = 98;
    cat.candidate.rsPercentile = 98;
    const discovery = makeDiscovery({
      allRows: [nvda, cat],
      rankedVisibleRows: [nvda, cat],
      visibleRows: [nvda, cat],
      pageRows: [nvda, cat],
      selectedRow: nvda,
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <Setups discovery={discovery} open={vi.fn()} />
      </QueryClientProvider>,
    );

    // Open "Why this setup?" before expanding comparison
    fireEvent.click(screen.getByRole("button", { name: "Why this setup?" }));
    expect(screen.getByRole("button", { name: "Hide rule details" })).toBeTruthy();

    const chartSvgBefore = screen.getByRole("img", { name: /Completed daily candlestick/i });
    const compareBtn = screen.getByRole("button", { name: "Compare 2" });
    fireEvent.click(compareBtn);

    // Chart SVG node is preserved (no remount), details stay open, comparison table renders
    const chartSvgAfter = screen.getByRole("img", { name: /Completed daily candlestick/i });
    expect(chartSvgAfter).toBe(chartSvgBefore);
    expect(screen.getByRole("button", { name: "Hide rule details" })).toBeTruthy();
    expect(screen.getByRole("table", { name: "Setup comparison table" })).toBeTruthy();
    expect(screen.getByText(/CAT has higher published RS \(98 vs 95\)/i)).toBeTruthy();

    // First Escape closes "Why this setup?", second Escape closes comparison and restores focus
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.getByRole("table", { name: "Setup comparison table" })).toBeTruthy();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("table", { name: "Setup comparison table" })).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Compare 2" }));
  });

  it("expires successive quotes and then the comparison without a new scan", () => {
    vi.useFakeTimers();
    try {
      vi.setSystemTime(new Date("2026-12-13T15:24:17Z"));
      const base = makeDiscovery({ paused: true });
      const [first, second] = base.rankedVisibleRows;
      first.price!.valid_until = "2026-12-13T15:24:18Z";
      second.sectorStrength5d = 2.2;
      second.evidence!.valid_until = "2026-12-13T15:24:21Z";
      render(<Setups discovery={base} open={vi.fn()} />);
      fireEvent.click(screen.getByRole("button", { name: "Compare 2" }));
      const table = within(screen.getByRole("table", { name: "Setup comparison table" }));
      const distances = () => table.queryAllByText(/%$/);
      expect(distances()).toHaveLength(2);
      act(() => vi.advanceTimersByTime(1000));
      expect(distances()).toHaveLength(1);
      act(() => vi.advanceTimersByTime(2000));
      expect(distances()).toHaveLength(0);
      expect(screen.getByText("Why first?")).toBeTruthy();
      act(() => vi.advanceTimersByTime(1000));
      expect(screen.getByText("Evidence changed")).toBeTruthy();
      expect(table.queryAllByText("Pass")).toHaveLength(0);
      fireEvent.click(screen.getByRole("button", { name: "Refresh comparison" }));
      expect(screen.queryByText("Evidence changed")).toBeNull();
      expect(document.activeElement).toBe(screen.getByRole("heading", { name: "Setups" }));
    } finally {
      vi.useRealTimers();
    }
  });

  it("keeps a replaced peer historical until an explicit refresh", () => {
    const base = makeDiscovery();
    const { rerender } = render(<Setups discovery={base} open={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Compare 2" }));
    const replacement = makeRow(103, "DE", "XLI", 402);
    const rows = [base.selectedRow!, replacement];
    const meta = new Map(base.metadataByConid);
    meta.set(103, { ...meta.get(102)!, conid: 103 });
    const next = { ...base, allRows: rows, rankedVisibleRows: rows, visibleRows: rows, metadataByConid: meta };
    rerender(<Setups discovery={next} open={vi.fn()} />);
    expect(screen.getByText("Evidence changed")).toBeTruthy();
    expect(screen.getByText("CAT")).toBeTruthy();
    expect(screen.queryByText("DE")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Refresh comparison" }));
    expect(screen.getByText("DE")).toBeTruthy();
    expect(screen.queryByText("CAT")).toBeNull();
    expect(screen.getByText("Why first?")).toBeTruthy();
  });

  it("hides outdated conclusions on rule change and restores heading focus when the trigger disappears", () => {
    const nvda = makeRow(101, "NVDA", "XLK", 142.36);
    const cat = makeRow(102, "CAT", "XLI", 388.9);
    cat.sectorStrength5d = 2.2;
    const base = makeDiscovery({
      allRows: [nvda, cat],
      rankedVisibleRows: [nvda, cat],
      visibleRows: [nvda, cat],
      pageRows: [nvda, cat],
      selectedRow: nvda,
    });

    const { rerender } = render(<Setups discovery={base} open={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Compare 2" }));
    expect(screen.getByText("Why first?")).toBeTruthy();

    // Rule revision changes + peer drops out -> Evidence changed hides old conclusion immediately
    const changedMeta = new Map(base.metadataByConid);
    changedMeta.set(101, { ...changedMeta.get(101)!, rulesRevision: "rev-2" });
    const changed = makeDiscovery({
      ...base,
      allRows: [nvda],
      rankedVisibleRows: [nvda],
      visibleRows: [nvda],
      pageRows: [nvda],
      selectedRow: nvda,
      metadataByConid: changedMeta,
    });
    rerender(<Setups discovery={changed} open={vi.fn()} />);

    expect(screen.queryByText("Why first?")).toBeNull();
    expect(screen.getByText("Evidence changed")).toBeTruthy();

    // Close restores focus to the shortlist heading because Compare button is gone (0 peers)
    fireEvent.click(screen.getByRole("button", { name: "Close setup comparison" }));
    expect(screen.queryByRole("button", { name: /Compare \d/ })).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("heading", { name: "Setups" }));
  });

  it("supports opt-in synthetic Agent challenge below the table, Escape-to-cancel-first, highlights, and dismiss restore", async () => {
    const { agentApi } = await import("@/services/agentApi");
    let resolveReply!: (val: import("@/types/setupChallenge").ChallengeReply) => void;
    let capturedReqId = "";
    const spy = vi.spyOn(agentApi, "challengeComparison").mockImplementation((body) => {
      capturedReqId = body.request_id;
      return new Promise((res) => {
        resolveReply = res;
      });
    });

    const nvda = makeRow(101, "NVDA", "XLK", 142.36);
    const cat = makeRow(102, "CAT", "XLI", 388.9);
    nvda.evidence!.evidence_ref = "ev_11111111111111111111111111";
    cat.evidence!.evidence_ref = "ev_22222222222222222222222222";
    cat.sectorStrength5d = 2.2;
    cat.evidence!.rs_percentile = 98;
    cat.candidate.rsPercentile = 98;
    const base = makeDiscovery({
      allRows: [nvda, cat],
      rankedVisibleRows: [nvda, cat],
      visibleRows: [nvda, cat],
      pageRows: [nvda, cat],
      selectedRow: nvda,
      sectors: [
        { symbol: "XLK", name: "Technology", conid: 1, rs_1w: 3.4, rs_1m: 4, rs_3m: 6, rs_intraday: 0.5, ret_1w: 4, ret_1m: 5, ret_3m: 7, ret_intraday: 0.6, coverage: "available", session_date: "2026-12-12", sector_ref: "sr_11111111111111111111111111" },
        { symbol: "XLI", name: "Industrials", conid: 2, rs_1w: 2.2, rs_1m: 2, rs_3m: 3, rs_intraday: 0.2, ret_1w: 2.5, ret_1m: 3, ret_3m: 4, ret_intraday: 0.3, coverage: "available", session_date: "2026-12-12", sector_ref: "sr_11111111111111111111111111" },
      ],
    });

    render(
      <Setups
        discovery={base}
        open={vi.fn()}
        challengeAvailability={{ provider: "openai", model: "gpt-5.4-mini", capabilityKey: "openai:gpt-5.4-mini" }}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Compare 2" }));
    expect(screen.getByText(/What could weaken NVDA’s case\?/i)).toBeTruthy();
    const trigger = screen.getByRole("button", { name: /Challenge comparison/i });
    fireEvent.click(trigger);
    expect(spy).toHaveBeenCalledTimes(1);
    expect(screen.getByText("Checking the comparison…")).toBeTruthy();

    // First Escape cancels pending challenge without closing comparison
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.getByRole("table", { name: "Setup comparison table" })).toBeTruthy();
    expect(screen.getByRole("button", { name: /Challenge comparison/i })).toBeTruthy();

    // Run again and resolve reviewed reply
    fireEvent.click(screen.getByRole("button", { name: /Challenge comparison/i }));
    await act(async () => {
      resolveReply({
        request_id: capturedReqId,
        status: "reviewed",
        valid_until: "2099-12-13T16:00:00Z",
        finding: {
          objection_code: "peer_rs_stronger",
          selected_alias: "A",
          peer_alias: "B",
          supporting_fact_ids: ["rs_greater:B:A"],
          counterpoint_fact_id: "sector_excess_greater:A:B",
          recheck_code: "recheck_next_published_rs_update",
          limitations: [],
        },
      });
      await Promise.resolve();
    });

    expect(screen.queryByText("Why first?")).toBeNull();
    expect(screen.getByText("CAT has stronger stock RS")).toBeTruthy();
    expect(screen.getByText(/Does CAT still lead when RS updates\?/i)).toBeTruthy();
    expect(screen.getByRole("cell", { name: /98, Peer advantage in Agent challenge/i })).toBeTruthy();
    expect(screen.getByRole("cell", { name: /\+3\.4 pp, Selected stock counterpoint in Agent challenge/i })).toBeTruthy();

    // Dismiss restores Why first? and full preview summary
    fireEvent.click(screen.getByRole("button", { name: "Dismiss Agent challenge" }));
    expect(screen.getByText("Why first?")).toBeTruthy();
    expect(screen.getByText(/NVDA leads this compared set/i)).toBeTruthy();
    spy.mockRestore();
  });
});

it("offers only current setup controls and delegates comparison to the existing preview", () => {
  const data = makeDiscovery();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const openWatchlists = vi.fn();
  let review: RegisteredReview | null = null;
  const registerReview = (_id: string, target: RegisteredReview | null) => { review = target; };
  const commands = () => review?.commands;
  const view = (discovery: DiscoveryState) => <MemoryRouter><QueryClientProvider client={client}>
    <Routes><Route element={<Outlet context={{ registerReview }} />}>
      <Route index element={<Setups discovery={discovery} open={vi.fn()} openWatchlists={openWatchlists} />} />
    </Route></Routes>
  </QueryClientProvider></MemoryRouter>;
  const { rerender } = render(view(data));
  const before = commands();
  expect(openWatchlists).not.toHaveBeenCalled();
  act(() => { before?.run("openWatchlists"); });
  expect(openWatchlists).toHaveBeenCalledWith(data.selectedRow?.asCandidate);
  act(() => { before?.run("compareSetups"); });
  expect(screen.getByRole("button", { name: "Close setup comparison" })).toBeVisible();
  expect(commands()?.available).not.toContain("compareSetups");
  rerender(view({ ...data, connected: false }));
  expect(commands()?.available).not.toContain("openWatchlists");
  expect(before?.run("openWatchlists")).toBe(false);
});

it("opens the stock watchlist disclosure without adding any instrument", () => {
  const add = vi.spyOn(parallaxApi, "watchlistAddInstrument");
  try {
    render(<QueryClientProvider client={new QueryClient()}>
      <StockWatchlistControl initiallyOpen stock={makeDiscovery().selectedRow!.asCandidate} lists={[{ id: "one", name: "Tech" }]} />
    </QueryClientProvider>);
    expect(screen.getByText("Add to watchlist")).toHaveFocus();
    expect(screen.getByRole("button", { name: "Add NVDA to watchlist" })).toBeVisible();
    expect(add).not.toHaveBeenCalled();
  } finally {
    add.mockRestore();
  }
});
