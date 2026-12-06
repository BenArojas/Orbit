import { describe, expect, it, vi, beforeEach } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import type { ReviewSnapshot, TradeReplayResponse } from "@/types/review";
import Review from "../screens/Review";
import { AgentCoachingCard } from "../agent/AgentCoachingCard";

vi.mock("@/services/reviewApi", () => ({
  getReview: vi.fn(),
  saveTradeJournal: vi.fn(),
  getTradeReplay: vi.fn(),
  exportReviewLedger: vi.fn(),
}));
vi.mock("@/hooks/usePaperBrokerConnection", () => ({
  usePaperBrokerStatus: () => ({ status: { data: { connected: true, account_mode: "paper", connected_port: 4002 } } }),
}));

import { exportReviewLedger, getReview, getTradeReplay, saveTradeJournal } from "@/services/reviewApi";

const SNAPSHOT: ReviewSnapshot = {
  connected: true, account_mode: "paper",
  trades: [{
    plan_id: "plan-1", conid: 101, symbol: "NVDA", instrument: "stock", direction: "long",
    playbook: "bo", traded_revision: 1, status: "closed",
    opened_at: "2026-11-10T14:45:00+00:00", closed_at: "2026-11-11T19:00:00+00:00",
    planned_risk_usd: "100", net_realized_usd: "298.00", realized_r: "2.9800",
    execution_quality: { planned_entry: "100.0000", avg_entry: "100.0500", slippage_cents: "5.00", slippage_r: "0.0250" },
    excursion: { mae_usd: "-50.00", mae_r: "-0.5000", mfe_usd: "400.00", mfe_r: "4.0000", source: "cached_daily_bars" },
    discipline: "followed_plan", time_of_day: "open_drive",
    journal: { tags: ["A+ setup"], notes: "Held to target.", market_posture: "healthy", updated_at: "2026-11-11T20:00:00Z" },
    timeline: [{ id: "fill:1", at: "2026-11-10T14:45:00+00:00", kind: "fill", label: "Buy fill", detail: "50 at 100.05" }],
  }],
  playbooks: [{ playbook: "bo", trades: 1, wins: 1, win_rate: "1.0000", average_r: "2.9800" }],
  unmatched: [],
  memory: [{ playbook: "bo", trades: 1, wins: 1, win_rate: "1.0000", average_r: "2.9800" }],
  last_reconciled_at: "2026-11-11T20:00:00Z",
  analytics: {
    summary: {
      closed_trades: 1, wins: 1, losses: 0, win_rate: "1.0000", net_realized_usd: "298.00",
      profit_factor: null, profit_factor_status: "no_losses",
      expectancy_usd: "298.00", expectancy_r: "2.9800",
      max_drawdown_usd: "0.00", max_drawdown_r: "0.0000",
      avg_slippage_cents: "5.00", avg_slippage_r: "0.0250",
    },
    equity_curve: [{
      at: "2026-11-11T19:00:00+00:00", plan_id: "plan-1", symbol: "NVDA",
      trade_usd: "298.00", cumulative_usd: "298.00", trade_r: "2.9800", cumulative_r: "2.9800",
      drawdown_usd: "0.00", drawdown_r: "0.0000",
    }],
    discipline: [{ key: "followed_plan", label: "Followed plan", trades: 1, wins: 1, win_rate: "1.0000", average_r: "2.9800", total_r: "2.9800", net_realized_usd: "298.00" }],
    by_posture: [{ key: "healthy", label: "Healthy market", trades: 1, wins: 1, win_rate: "1.0000", average_r: "2.9800", total_r: "2.9800", net_realized_usd: "298.00" }],
    by_time_of_day: [{ key: "open_drive", label: "Open drive (9:30-10:30 ET)", trades: 1, wins: 1, win_rate: "1.0000", average_r: "2.9800", total_r: "2.9800", net_realized_usd: "298.00" }],
  },
};

const REPLAY: TradeReplayResponse = {
  plan_id: "plan-1", conid: 101, symbol: "NVDA", instrument: "stock", direction: "long",
  timeframe: "1d", bars_available: false, candles: [],
  markers: [{ id: "fill:1", time: 1762785000, at: "2026-11-10T14:45:00+00:00", price: 100.05, kind: "entry", label: "Entry (50 @ 100.05)", detail: "BOT 50 at $100.05" }],
  levels: [{ kind: "entry", label: "Planned entry ($100)", price: 100 }],
};

function renderReview() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><MemoryRouter><Review /></MemoryRouter></QueryClientProvider>);
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(getReview).mockResolvedValue(SNAPSHOT);
  vi.mocked(getTradeReplay).mockResolvedValue(REPLAY);
  vi.mocked(saveTradeJournal).mockResolvedValue({
    tags: ["A+ setup", "chased"], notes: "Updated note", market_posture: "healthy", updated_at: "2026-11-11T21:00:00Z",
  });
  vi.mocked(exportReviewLedger).mockResolvedValue("plan_id,symbol\nplan-1,NVDA\n");
});

describe("Track 5 Review Performance Lab & Coaching", () => {
  it("renders plain-English KPIs, slices, journal editor, and replay dialog", async () => {
    renderReview();
    expect(await screen.findByText("Performance overview")).toBeInTheDocument();
    expect(screen.getByText("Win-to-loss dollars")).toBeInTheDocument();
    expect(screen.getByText("No losses yet")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Market Posture" }));
    expect(screen.getByRole("rowheader", { name: "Healthy market" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Time of Day" }));
    expect(screen.getByText("Open drive (9:30-10:30 ET)")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /NVDA/i }));
    fireEvent.click(screen.getByRole("button", { name: "chased" }));
    fireEvent.click(screen.getByRole("button", { name: "Save journal" }));
    await waitFor(() => expect(saveTradeJournal).toHaveBeenCalledWith("plan-1", expect.objectContaining({ tags: ["A+ setup", "chased"] })));
    fireEvent.click(screen.getByRole("button", { name: "Replay on chart" }));
    expect(await screen.findByRole("dialog", { name: "Trade replay on chart" })).toBeInTheDocument();
    expect(await screen.findByText("Entry (50 @ 100.05)")).toBeInTheDocument();
  });

  it("renders read-only AgentCoachingCard with privacy state", () => {
    render(<AgentCoachingCard pending={false} error={null} onDismiss={() => undefined} result={{
      kind: "critique",
      data: {
        status: "answered", target_label: "NVDA long stock plan",
        content: "Earnings in 2 days creates overnight gap risk.",
        checks: [{ severity: "risk", category: "earnings", title: "Earnings in 2 days", detail: "Gap risk." }],
        shared_positions: false, used_memory: true,
      },
    }} />);
    expect(screen.getByText(/Positions private/i)).toBeInTheDocument();
    expect(screen.getByText(/History included/i)).toBeInTheDocument();
    expect(screen.getByText("Earnings in 2 days")).toBeInTheDocument();
  });
});
