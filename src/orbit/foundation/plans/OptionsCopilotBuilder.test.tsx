import { describe, expect, it, vi } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { OptionsCopilotBuilder } from "./OptionsCopilotBuilder";
import { optionsApi } from "@/services/optionsApi";
import type { OptionIntentResponse } from "@/types/optionsCopilot";

vi.mock("@/services/optionsApi", () => ({ optionsApi: { proposeIntent: vi.fn() } }));

const MOCK_RESPONSE: OptionIntentResponse = {
  underlying_conid: 416904, underlying_symbol: "SPX", underlying_sec_type: "IND",
  spot_price: 5982, expiration: "20261208", dte: 1, chart_levels: { atr_14: 45 },
  expected_move: 55, smaller_underlying_hint: "Consider XSP (1/10th-size Mini-SPX) for tighter sizing.",
  choices: [{
    tier: "steady", label: "Steady (Debit Spread)", strategy_summary: "SPX 20261208 $5980/$5970 Bear Put Spread",
    instrument: "option_spread",
    risk_card: {
      headline: "Max you can lose: $400. Needs SPX to reach 5950.00 to estimate ~$550 profit.",
      max_loss: "400", estimated_profit_at_target: "550.00", breakeven: "5976.00",
      contracts: 1, net_cost_per_contract: "400", liquidity_status: "liquid", liquidity_warning: null,
    },
    pro_details: { delta: -0.25, gamma: 0.01, theta: -1.1, vega: 0.8, iv: 0.18, dte: 1 },
    suggested_draft: {
      conid: 9001, instrument: "option_spread", entry: "4.00", trigger: null, stop: null,
      targets: [], risk_budget: "400", horizon: "intraday", entry_expires_at: null, playbook: null, watching: true,
    },
  }],
};

describe("OptionsCopilotBuilder", () => {
  it("renders plain-English risk card, collapsible pro details, and XSP hint", async () => {
    vi.mocked(optionsApi.proposeIntent).mockResolvedValue(MOCK_RESPONSE);
    render(<QueryClientProvider client={new QueryClient()}><OptionsCopilotBuilder onClose={() => undefined} /></QueryClientProvider>);
    fireEvent.click(screen.getByRole("button", { name: "Quick proposal" }));
    fireEvent.click(screen.getByRole("button", { name: /Propose 3 options/i }));
    await waitFor(() => expect(screen.getByText(/Steady \(Debit Spread\)/i)).toBeInTheDocument());
    expect(screen.getByText(/Max you can lose: \$400/i)).toBeInTheDocument();
    expect(screen.getByText(/Consider XSP/i)).toBeInTheDocument();
    expect(screen.getByText(/Pro details \(Greeks & IV\)/i)).toBeInTheDocument();
  });
  it("disables staging when inputs become stale and omits collapsed custom levels", async () => {
    vi.mocked(optionsApi.proposeIntent).mockClear();
    vi.mocked(optionsApi.proposeIntent).mockResolvedValue(MOCK_RESPONSE);
    render(<QueryClientProvider client={new QueryClient()}><OptionsCopilotBuilder onClose={() => undefined} /></QueryClientProvider>);
    fireEvent.click(screen.getByRole("button", { name: "Quick proposal" }));

    // Expand custom levels, enter a value, then collapse before proposing -> should submit null levels
    fireEvent.click(screen.getByRole("button", { name: /Custom price levels/i }));
    fireEvent.change(screen.getByPlaceholderText(/Auto from spot/i), { target: { value: "5980" } });
    fireEvent.click(screen.getByRole("button", { name: /Hide custom price levels/i }));
    fireEvent.click(screen.getByRole("button", { name: /Propose 3 options/i }));

    await waitFor(() => expect(screen.getByText(/Steady \(Debit Spread\)/i)).toBeInTheDocument());
    expect(vi.mocked(optionsApi.proposeIntent)).toHaveBeenLastCalledWith(expect.objectContaining({
      trigger_level: null, target_level: null, stop_level: null,
    }));

    const stageBtn = screen.getByRole("button", { name: /Stage as draft plan/i });
    expect(stageBtn).toBeEnabled();

    // Changing risk budget marks proposal stale and disables staging
    fireEvent.change(screen.getByLabelText("Copilot max risk"), { target: { value: "200" } });
    expect(screen.getByText(/Inputs changed since this scan/i)).toBeVisible();
    expect(stageBtn).toBeDisabled();
  });
});
