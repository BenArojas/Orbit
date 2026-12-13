import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import type { DiscoveryRow, DiscoveryState } from "@/types/ideasDiscovery";
import type { Evidence, PriceObservation } from "@/types/marketScanner";
import { Setups } from "./Setups";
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
    valid_until: "2026-12-13T16:00:00Z",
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
    sectorStrength5d: 3.4,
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
    board: null,
    boardError: null,
    sourceAsOf: "2026-12-13T15:24:15Z",
    lastCheckedAt: "2026-12-13T15:24:16Z",
    sectors: [
      { symbol: "XLK", name: "Technology", conid: 1, rs_1w: 3.4, rs_1m: 4.0, rs_3m: 6.0, rs_intraday: 0.5, ret_1w: 4.0, ret_1m: 5.0, ret_3m: 7.0, ret_intraday: 0.6, coverage: "available", session_date: "2026-12-12" },
      { symbol: "XLI", name: "Industrials", conid: 2, rs_1w: 2.2, rs_1m: 2.0, rs_3m: 3.0, rs_intraday: 0.2, ret_1w: 2.5, ret_1m: 3.0, ret_3m: 4.0, ret_intraday: 0.3, coverage: "available", session_date: "2026-12-12" },
    ],
    sectorSummary: { ahead: 2, available: 2, total: 2, missingNames: [] },
    posture: "selective",
    activePlaybooks: ["bo", "lpb"],
    scanner: { rows, page: 0, pages: 1, count: rows.length, checked: rows.length, setPage: vi.fn() },
    allRows: rows,
    visibleRows: rows,
    pageRows: rows,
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
      pending: 0, filtered: 0, failed: 0, brokerCount: 2, leaderCount: 2, watchlistCount: 0, deduplicatedCount: 2,
    },
    announcement: "",
    ...overrides,
  };
}

describe("Shortlist A UI (Setups + DiscoveryControls)", () => {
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
});
