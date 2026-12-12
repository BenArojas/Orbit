import type { ReactElement } from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { toast } from "sonner";
import { afterEach, expect, it, vi } from "vitest";
import type { OptionPosition, OptionQuote } from "@/types/liveOptions";
import { HoldingsTable } from "./HoldingsTable";
import { OrbitTradeCard } from "./OrbitTradeCard";
import { liveApi, type LiveHolding, type LiveOrbitTrade } from "./api";
import { useLiveActions } from "./useLiveActions";

vi.mock("../components/CatalystBadge", () => ({ CatalystBadge: () => null }));

const blockReason = "Close both spread legs together at IBKR.";

function renderLive(view: ReactElement) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      {view}
    </QueryClientProvider>,
  );
}

afterEach(() => vi.restoreAllMocks());

function spreadTrade(): LiveOrbitTrade {
  return {
    plan_id: "spread", symbol: "SPX", conid: 9001, revision: 1, instrument: "option_spread",
    status: "closed", horizon: "intraday", open_quantity: "1", planned_quantity: "1",
    events: [], targets: [], open_orders: [], exit_block_reason: blockReason,
    can_exit: true, can_tighten: true, can_stop_to_entry: true, can_modify_stop: true,
    can_widen: true, can_partial_trim: true, can_pyramid_add: true,
    playbook: null, right: null, expiry: null, strike: null, filled_quantity: "1", unfilled_quantity: "0",
    sold_quantity: "0", avg_entry: "4.00", current_price: null, market_data_type: "unknown", realized_pnl: "0",
    unrealized_pnl: null, total_pnl: null, current_stop: null, stop_order_ids: [], stop_modify_reason: null,
    can_cancel_armed: false, worst_case: null, worst_case_note: "", planned_risk: "400",
    time_exit: null, partial_fill: null, target1_fork: null,
  };
}

it("shows why a spread can't exit even when stale stock controls are present", () => {
  const trade = spreadTrade();
  renderLive(<OrbitTradeCard trade={trade} widenOpen setWiden={vi.fn()} />);
  expect(screen.getByText(blockReason)).toBeVisible();
  expect(screen.getByText("Option spread")).toBeVisible();
  expect(screen.queryByText(/shares open/i)).toBeNull();
  expect(screen.queryByRole("button", { name: /Exit now|Tighten stop|Stop to entry|Widen stop|Trim|Add/i })).toBeNull();
});

function quote(price: string | null, overrides: Partial<OptionQuote> = {}): OptionQuote {
  return { price, method: "midpoint", source: "live", received_at: "2026-12-12T16:00:00Z", age_seconds: 2,
    greeks: null, ...overrides };
}

function spreadPosition(): OptionPosition {
  return {
    kind: "option_spread", symbol: "SPX", state: "open", quantity: "1", entered: "1", exited: "0",
    entry_limit: "4.00", entry_debit: "4.00", entry_cost: "400", open_pnl: "50", realized_pnl: null, mark: "4.50", multiplier: "100",
    fees: "0.60", expiry: "20261212", days_to_expiry: 0, quote_source: "live", attention_reason: null,
    underlying: { conid: 416904, symbol: "SPX", asset_type: "index", quote: quote("5972", { method: "last" }) },
    levels: { target_price: "5950", trigger_price: "5980", stop_price: "5995" },
    legs: [
      { conid: 9001, side: "long", quantity: "1", strike: "5980", right: "P", expiry: "20261212",
        quote: quote("7.60", { greeks: { delta: -0.42 } }) },
      { conid: 9002, side: "short", quantity: "-1", strike: "5970", right: "P", expiry: "20261212", quote: quote("3.10") },
    ],
  };
}

it("shows one reconciled spread with signed legs, estimated P&L, saved levels, and quote details", () => {
  const trade = { ...spreadTrade(), option_position: spreadPosition() };
  renderLive(<OrbitTradeCard trade={trade} widenOpen={false} setWiden={vi.fn()} />);
  expect(screen.getByText("Expires today")).toBeVisible();
  expect(screen.getByText("5,972.00")).toBeVisible();
  expect(screen.getByText("8 pts below trigger")).toBeVisible();
  expect(screen.getByText("$400.00")).toBeVisible();
  expect(screen.getByText("+$50.00")).toBeVisible();
  expect(screen.getByText("+1")).toBeVisible();
  expect(screen.getByText("−1")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Exit now" })).toBeNull();
  fireEvent.click(screen.getByText("Details"));
  expect(screen.getByText(/long midpoint minus the short midpoint/i)).toBeVisible();
  expect(screen.getByText("Delta")).toBeVisible();
  expect(screen.getByText("-0.420")).toBeVisible();
});

it("shows a missing leg as a position check without showing spread P&L or an exit", () => {
  const position = spreadPosition();
  position.state = "check_positions";
  position.legs[1].quantity = "0";
  position.quantity = position.mark = position.entry_cost = position.open_pnl = null;
  position.attention_reason = "Only one leg matches the broker positions.";
  const trade = { ...spreadTrade(), option_position: position };
  renderLive(<OrbitTradeCard trade={trade} widenOpen={false} setWiden={vi.fn()} />);
  expect(screen.getByText("Check positions")).toBeVisible();
  expect(screen.getByText("Missing")).toBeVisible();
  expect(screen.getByText("Unverified")).toBeVisible();
  expect(screen.getByText("Check positions at IBKR.")).toBeVisible();
  expect(screen.getByRole("button", { name: "Refresh positions" })).toBeEnabled();
  expect(screen.queryByRole("button", { name: "Exit now" })).toBeNull();
});

it("keeps a stale independently verified single option actionable and uses a dash for unknown mark and P&L", () => {
  const spread = spreadPosition();
  const position: OptionPosition = {
    ...spread, kind: "option", legs: [{ ...spread.legs[0], quote: quote(null, { age_seconds: 120 }) }],
    mark: null, open_pnl: null, attention_reason: "Waiting for a fresh two-sided option quote.",
  };
  const trade: LiveOrbitTrade = { ...spreadTrade(), instrument: "option", option_position: position, exit_block_reason: null };
  renderLive(<OrbitTradeCard trade={trade} widenOpen={false} setWiden={vi.fn()} />);
  expect(screen.getByText("Option quote · 2 min old")).toBeVisible();
  expect(screen.getAllByLabelText("Unavailable")).toHaveLength(2);
  expect(screen.getByText("5,972.00")).toBeVisible();
  expect(screen.getByRole("button", { name: "Exit now" })).toBeEnabled();
});

it("shows a realized result for a closed position and only entry information for an armed option", () => {
  const spread = spreadPosition();
  const closed: OptionPosition = { ...spread, state: "closed", quantity: "0", realized_pnl: "50", underlying: null };
  const armed: OptionPosition = { ...spread, state: "armed", quantity: "0", entry_cost: null, open_pnl: null };
  const trade = { ...spreadTrade(), can_exit: false, can_cancel_armed: false };
  renderLive(<>
    <OrbitTradeCard trade={{ ...trade, option_position: closed }} widenOpen={false} setWiden={vi.fn()} />
    <OrbitTradeCard trade={{ ...trade, option_position: armed, can_cancel_armed: true }} widenOpen={false} setWiden={vi.fn()} />
  </>);
  expect(screen.getByText("Realized P&L")).toBeVisible();
  expect(screen.getByText("+$50.00")).toBeVisible();
  expect(screen.getByText("Pending entry")).toBeVisible();
  expect(screen.getByText("$4.00 limit")).toBeVisible();
  expect(screen.queryByText("Est. open P&L")).toBeNull();
  expect(screen.queryByText("Entry cost")).toBeNull();
  expect(screen.getByRole("button", { name: "Cancel armed order" })).toBeEnabled();
});

it("replaces both spread-leg holding close controls while preserving an unrelated close", () => {
  const held = {
    conid: 9001, label: "SPX long", symbol: "SPX long", quantity: 1,
    is_option: true, is_orbit: false, sec_type: "OPT", multiplier: "100",
    avg_cost: "4.00", protection_status: "option_defined_risk", exit_block_reason: blockReason,
  } as LiveHolding;
  const holdings = [
    held,
    { ...held, conid: 9002, symbol: "SPX short", label: "SPX short", quantity: -1 },
    { ...held, conid: 20, symbol: "PLTR", label: "PLTR", exit_block_reason: null },
  ];
  const action = { isPending: false, mutate: vi.fn() };
  renderLive(<HoldingsTable holdings={holdings} connected closeHolding={action} protectingConid={null}
    setProtectingConid={vi.fn()} setProtectStop={vi.fn()} protectStop=""
    protectHolding={action} adoptHolding={action} />);
  expect(screen.getAllByText(blockReason)).toHaveLength(2);
  expect(screen.queryByRole("button", { name: /Close SPX/ })).toBeNull();
  expect(screen.getByRole("button", { name: "Close PLTR" })).toBeEnabled();
});

function FlattenAction() {
  const { flattenOrbit } = useLiveActions();
  return <button onClick={() => flattenOrbit.mutate()}>Flatten Orbit</button>;
}

it("reports partial flatten separately from submitted exits and canceled entries", async () => {
  vi.spyOn(liveApi, "flattenOrbit").mockResolvedValue({
    scope: "orbit_only", exited_trades: [{ plan_id: "stock" }], canceled_armed: [],
    skipped_exits: [{ plan_id: "spread", symbol: "SPX", reason: blockReason }],
    untouched_holdings_count: 2, untouched_working_orders_count: 0,
  });
  const notify = vi.spyOn(toast, "info").mockImplementation(() => "");
  renderLive(<FlattenAction />);
  fireEvent.click(screen.getByRole("button", { name: "Flatten Orbit" }));
  await waitFor(() => expect(notify).toHaveBeenCalledWith(
    "Orbit flatten incomplete. 1 exits submitted, 0 armed entries canceled. 1 skipped.",
    { description: `SPX — ${blockReason}` },
  ));
});
