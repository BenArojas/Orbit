import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { optionsApi } from "@/services/optionsApi";
import type { OptionComparisonResult, RankedContract } from "@/types/optionComparison";
import { plansApi, type Draft } from "./api";
import { OptionsCopilotBuilder } from "./OptionsCopilotBuilder";

function ranked(index: number): RankedContract {
  const expiry = "20270202", strike = 100 + index, conid = 1000 + index;
  return {
    candidate: {
      selection: { expiry, long_conid: conid, long_strike: String(strike), short_conid: null, short_strike: null },
      long: { conid, strike, right: "C", expiry, trading_class: "DEMO", bid: 3.31, ask: 3.34, tick: 0.01, iv: 0.2,
        quoted_at: new Date().toISOString() },
      short: null, multiplier: 100, expires_at: "2027-02-02T21:00:00Z", priced_at: new Date().toISOString(),
    },
    rank: index + 1, debit: 3.37, quoted_debit: 3.34, cost: 337,
    target_pnl: 295, invalidation_pnl: -141, reward_risk: 2.09, stressed_target_pnl: 152,
    stressed_invalidation_pnl: -135, stressed_ratio: 1.12, stressed_rank: 2,
    payoff: [{ spot: 98, pnl: -141 }, { spot: 100, pnl: -15 }, { spot: 105, pnl: 295 }],
  };
}

function comparison(contracts = [ranked(0)]): OptionComparisonResult {
  return {
    symbol: "DEMO", underlying_conid: 88, underlying_price: 100, checked_at: new Date().toISOString(),
    valid_until: new Date(Date.now() + 30_000).toISOString(),
    coverage: { eligible_expiries: ["20270202"], checked_expiries: ["20270202"], requested_strikes: 5,
      usable_legs: 5, considered_structures: contracts.length, checked_contracts: [], unranked_structures: 0 },
    contracts, assumptions: ["European pricing model"], reason: null, draft: null,
  };
}

const draft: Draft = {
  conid: 1000, instrument: "option", entry: "3.37", trigger: null, stop: null, targets: [],
  risk_budget: "400", horizon: "swing", entry_expires_at: null, playbook: null, watching: true,
};

function builder() {
  const onCreated = vi.fn();
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <OptionsCopilotBuilder onClose={vi.fn()} onCreated={onCreated} />
  </QueryClientProvider>);
  return onCreated;
}

function fillThesis() {
  for (const [label, value] of Object.entries({
    Symbol: "DEMO", Thesis: "up", "Underlying trigger": "100", "Underlying target": "105",
    Invalidation: "98", "Max debit": "400", "Timing preset": "swing",
  })) fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

function submitComparison() {
  fireEvent.click(screen.getByRole("button", { name: "Compare contracts" }));
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

it("loads editable levels, keeps the time and expiry independent, and collapses successful results to a short comparison", async () => {
  const compare = vi.spyOn(optionsApi, "compareOptions").mockResolvedValue(comparison(Array.from({ length: 8 }, (_, index) => ranked(index))));
  vi.spyOn(optionsApi, "comparisonLevels").mockResolvedValue({
    symbol: "DEMO", underlying_conid: 88, levels: { pdh: 100, pdl: 98, resistance: 105, support: 92 },
  });
  vi.spyOn(plansApi, "list").mockResolvedValue({ items: [] });
  builder();
  fillThesis();
  fireEvent.click(screen.getByRole("button", { name: "Load saved levels" }));
  const chart = await screen.findByRole("button", { name: "Use chart levels" });
  await waitFor(() => expect(chart).toBeEnabled());
  fireEvent.click(chart);
  fireEvent.change(screen.getByLabelText("Underlying target"), { target: { value: "106" } });
  fireEvent.change(screen.getByLabelText("Min DTE"), { target: { value: "47" } });
  submitComparison();

  const results = await screen.findByRole("region", { name: "Contract comparison" });
  expect(compare).toHaveBeenCalledWith({ thesis: expect.objectContaining({
    symbol: "DEMO", trigger: "100", target: "106", invalidation: "98", min_dte: 47, max_dte: 60,
    expected_move_at: expect.stringMatching(/T.*Z$/),
  }) });
  expect(screen.getByRole("region", { name: "Compared thesis" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Compare contracts" })).toBeNull();
  expect(within(results).getAllByRole("button", { name: /Review plan for/ })).toHaveLength(3);
  expect(within(results).getAllByText("2.09×")).toHaveLength(3);
  fireEvent.click(screen.getByRole("button", { name: "Show all 8" }));
  expect(within(results).getAllByRole("button", { name: /Review plan for/ })).toHaveLength(8);
  fireEvent.click(screen.getByText("Payoff chart"));
  expect(screen.getByRole("img", { name: "Estimated P&L at the expected move time" })).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Edit inputs" }));
  expect(screen.getByLabelText("Underlying target")).toHaveValue(106);
  expect(within(results).getAllByRole("button", { name: /Review plan for/ }).every((button) => button.hasAttribute("disabled"))).toBe(true);
});

it("rechecks the displayed contract before review and before creation and forces a new confirmation after debit changes", async () => {
  const first = comparison();
  const fresh = { ...first, draft };
  const repriced = { ...first, contracts: [{ ...ranked(0), cost: 352, debit: 3.52 }], draft: { ...draft, entry: "3.52" } };
  const recheck = vi.spyOn(optionsApi, "compareOptions").mockResolvedValueOnce(first).mockResolvedValueOnce(fresh).mockResolvedValue(repriced);
  const create = vi.spyOn(plansApi, "create").mockResolvedValue({ id: "draft", revision: 1, created_at: new Date().toISOString(), draft: repriced.draft });
  const onCreated = builder();
  fillThesis();
  submitComparison();
  fireEvent.click(await screen.findByRole("button", { name: /Review plan for/ }));
  const panel = await screen.findByRole("region", { name: "Review editable option draft" });
  expect(within(panel).getByText("DEMO $100 call")).toBeVisible();
  expect(create).not.toHaveBeenCalled();
  expect(recheck.mock.calls[1][0].selection?.long_conid).toBe(1000);

  fireEvent.click(within(panel).getByRole("button", { name: "Recheck and stage draft" }));
  expect(await screen.findByText(/checked debit changed/i)).toBeVisible();
  expect(create).not.toHaveBeenCalled();
  fireEvent.click(within(panel).getByRole("button", { name: "Recheck and stage draft" }));
  await waitFor(() => expect(create).toHaveBeenCalledExactlyOnceWith(repriced.draft));
  expect(onCreated).toHaveBeenCalledTimes(1);
});

it("displays no reliable comparison and no review action when the broker quote is unavailable", async () => {
  vi.spyOn(optionsApi, "compareOptions").mockResolvedValue({
    ...comparison([]), valid_until: null, reason: "A fresh live underlying quote is unavailable.",
  });
  builder();
  fillThesis();
  submitComparison();
  expect(await screen.findByText("No reliable comparison")).toBeVisible();
  expect(screen.getByText("A fresh live underlying quote is unavailable.")).toBeVisible();
  expect(screen.queryByRole("button", { name: /Review plan/ })).toBeNull();
});
