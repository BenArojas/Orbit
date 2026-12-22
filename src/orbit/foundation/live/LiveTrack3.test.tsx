import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import type { BrokerStatus } from "@/types/brokerConnection";
import { PaperWorkspaceNotice } from "../components/PaperWorkspaceNotice";
import { AccountStrip } from "./AccountStrip";
import { HoldingProtectRow } from "./HoldingProtectRow";
import { PartialTrimControls } from "./PartialTrimControls";
import type { LiveHolding, LiveOrbitTrade, LiveSnapshot } from "./api";

function wrap(ui: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe("Track 3 Live trade management UI", () => {
  it("distinguishes a connected broker from a cached account snapshot", () => {
    const connection = { connected: true, adapter_state: "connected" } as BrokerStatus;
    const snapshot = { checked_at: "2026-12-08T16:22:00Z", account_summary: { freshness: "fresh" } } as LiveSnapshot;
    const view = (observedAt: number) => <MemoryRouter><PaperWorkspaceNotice connection={connection}
      statusUnavailable={false} snapshot={snapshot} observedAt={observedAt} /></MemoryRouter>;
    const displayed = render(view(Date.parse("2026-12-08T16:22:04Z")));
    expect(screen.getByText("IBKR connected")).toBeVisible();
    expect(screen.getByText(/account snapshot checked/i)).toBeVisible();
    expect(screen.queryByRole("link", { name: "Broker settings" })).toBeNull();
    displayed.rerender(view(Date.parse("2026-12-08T16:23:00Z")));
    expect(screen.getByText("IBKR connected")).toBeVisible();
    expect(screen.getByText(/cached account snapshot/i)).toBeVisible();
  });

  it("shows Total Open Risk at Stops in AccountStrip", () => {
    render(
      <AccountStrip
        acct={{
          account_value: "50000.00",
          invested: "20000.00",
          cash: "30000.00",
          buying_power: "60000.00",
          day_pnl: "250.00",
          total_open_risk_at_stops: "700.00",
          total_open_risk_pct: 1.4,
          freshness: "fresh",
        }}
      />,
    );
    expect(screen.getByText("Open risk at stops")).toBeTruthy();
    expect(screen.getByText("$700.00 (1.40%)")).toBeTruthy();
  });

  it("reports unavailable risk when no positions are covered", () => {
    render(<AccountStrip covered={false} uncovered acct={{ account_value: "50000", invested: "20000", cash: "30000",
      buying_power: "60000", day_pnl: null, total_open_risk_at_stops: "0.00", total_open_risk_pct: 0, freshness: "fresh" }} />);
    expect(screen.getByText("Risk at covered stops").nextElementSibling).toHaveTextContent("Unavailable");
  });

  it("keeps missing daily P&L neutral and distinguishes a refresh from a completed snapshot", () => {
    const acct = { account_value: "50000", invested: "20000", cash: "30000", buying_power: "60000",
      day_pnl: null, total_open_risk_at_stops: "0.00", total_open_risk_pct: 0, freshness: "fresh" };
    const view = render(<AccountStrip acct={acct} refreshing />);
    const today = screen.getByText("Today").nextElementSibling;
    expect(today).toHaveTextContent("Updating…");
    expect(today).not.toHaveClass("live-up");
    view.rerender(<AccountStrip acct={acct} />);
    expect(today).toHaveTextContent("Unavailable");
    expect(today).not.toHaveClass("live-down");
    expect(today).not.toHaveClass("live-up");
    view.rerender(<AccountStrip acct={{ ...acct, day_pnl: "15.00" }} refreshing />);
    expect(today).toHaveTextContent("+$15.00");
    expect(today).toHaveClass("live-up");
  });

  it("renders quick stop presets and Adopt into Orbit on HoldingProtectRow", () => {
    const holding: LiveHolding = {
      conid: 265598,
      symbol: "AAPL",
      label: "AAPL",
      sec_type: "STK",
      is_option: false,
      is_orbit: false,
      quantity: 50,
      avg_cost: "180.00",
      market_price: "190.00",
      market_value: "9500.00",
      unrealized_pnl: "500.00",
      unrealized_pct: 5.56,
      daily_pnl: "100.00",
      vs_spy_3m: 4.2,
      expiry: null,
      dte: null,
      right: null,
      strike: null,
      multiplier: "1",
      at_risk_value: null,
      protection_status: "no_stop",
      stop_price: null,
      protect_presets: [
        { id: "atr_1x", label: "-1 Normal Swing", pro_label: "-1 ATR", price: "186.50", eligible: true },
        { id: "pct_5", label: "-5% buffer", pro_label: "-5%", price: "180.50", eligible: true },
      ],
    };
    render(
      <table>
        <tbody>
          <HoldingProtectRow
            h={holding}
            protectStop="185.00"
            setProtectStop={vi.fn()}
            onCancel={vi.fn()}
            protectHolding={{ isPending: false, mutate: vi.fn() }}
            adoptHolding={{ isPending: false, mutate: vi.fn() }}
          />
        </tbody>
      </table>,
    );
    expect(screen.getByText("-1 Normal Swing ($186.50)")).toBeTruthy();
    expect(screen.getByText("Adopt into Orbit")).toBeTruthy();
  });

  it("renders Trim 25% and Trim 50% when can_partial_trim is true", () => {
    const trade = {
      plan_id: "p1",
      symbol: "AAPL",
      can_partial_trim: true,
    } as LiveOrbitTrade;
    wrap(<PartialTrimControls trade={trade} />);
    expect(screen.getByText("Trim 25%")).toBeTruthy();
    expect(screen.getByText("Trim 50%")).toBeTruthy();
  });
});
