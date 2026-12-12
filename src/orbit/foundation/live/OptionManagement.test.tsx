import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { OptionPosition } from "@/types/liveOptions";
import type { OptionExitPreview, OptionExitResult, OptionExitStatus } from "@/types/optionManagement";
import { liveApi, type LiveOrbitTrade } from "./api";
import { OptionPositionCard } from "./components/OptionPositionCard";

const broker = { mode: "paper" as "paper" | "live" };

function position(spread: boolean, fresh = true): OptionPosition {
  const quote = { price: "4.50", source: "live" as const, method: "midpoint" as const,
    received_at: new Date().toISOString(), age_seconds: 1, greeks: null };
  const leg = { conid: 9001, side: "long" as const, quantity: "2", strike: "5980", right: "P", expiry: "20261218", quote };
  return {
    kind: spread ? "option_spread" : "option", symbol: "SPX", state: "open", quantity: "2", entered: "2", exited: "0",
    entry_limit: "4.00", entry_debit: "4", entry_cost: "800", open_pnl: fresh ? "100" : null, realized_pnl: null,
    mark: fresh ? "4.50" : null, multiplier: "100", fees: "2", expiry: "20261218", days_to_expiry: 5,
    underlying: null, levels: null, quote_source: "live",
    attention_reason: fresh ? null : "Waiting for a fresh two-sided option quote.",
    legs: spread ? [leg, { ...leg, conid: 9002, side: "short", strike: "5970", quantity: "-2" }] : [leg],
  };
}

function card(spread = true, fresh = true, blocked = false) {
  const trade = {
    plan_id: "paper-plan", revision: 1, can_exit: !spread && !blocked, can_cancel_armed: false,
    instrument: spread ? "option_spread" : "option", symbol: "SPX",
    option_position: position(spread, fresh), exit_block_reason: spread || blocked ? "Check positions at IBKR." : null,
  } as LiveOrbitTrade;
  const query = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  query.setQueryData(["tws-status"], { account_mode: broker.mode, connected: true,
    connected_port: broker.mode === "paper" ? 4002 : 4001, connection_id: `broker-${broker.mode}` });
  render(<QueryClientProvider client={query}>
    <OptionPositionCard trade={trade} />
  </QueryClientProvider>);
}

const request = { plan_id: "paper-plan", quantity: 1, limit_price: "4.25" };
const working: OptionExitResult = {
  ...request, order_ref: "ORBIT:P2:paper-plan:1:option-exit-valid", order_id: 100,
  status: "working", filled_quantity: 0, can_cancel: true, paper_only: true, reason: null,
};

function preview(): OptionExitPreview {
  return {
    ...request, symbol: "SPX", open_quantity: 2, remaining_quantity: 1, min_tick: "0.05", bid: "4.25",
    ask: "4.50", gross_proceeds: "425", gross_pnl: "25", remaining_debit: "400", exchange: "CBOE",
    expires_at: new Date(Date.now() + 30_000).toISOString(), preview_token: "first-preview-token",
    paper_only: true, order_type: "LMT", tif: "DAY",
  };
}

function status(active: OptionExitResult | null = null): OptionExitStatus {
  return { active, available: true, reason: null };
}

async function showPreview() {
  fireEvent.click(await screen.findByRole("button", { name: "Manage paper exit" }));
  fireEvent.change(screen.getByLabelText("Spread units"), { target: { value: "1" } });
  fireEvent.change(screen.getByLabelText("Limit credit per unit"), { target: { value: "4.25" } });
  fireEvent.click(screen.getByRole("button", { name: "Preview paper exit" }));
  return screen.findByRole("button", { name: "Submit paper exit" });
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  broker.mode = "paper";
});

it("requires an explicit confirmation after preview before submitting a single paper limit order", async () => {
  let active: OptionExitResult | null = null;
  vi.spyOn(liveApi, "optionExitStatus").mockImplementation(async () => status(active));
  const previewCall = vi.spyOn(liveApi, "previewOptionExit").mockResolvedValue(preview());
  const submit = vi.spyOn(liveApi, "submitOptionExit").mockImplementation(async () => active = working);
  card();
  const send = await showPreview();
  expect(previewCall).toHaveBeenCalledExactlyOnceWith(request);
  expect(send).toBeDisabled();
  expect(screen.getByText("+$25.00")).toBeVisible();
  expect(screen.getByText("1 unit")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Exit now" })).toBeNull();
  expect(submit).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("checkbox", { name: "Confirm this paper DAY limit exit" }));
  fireEvent.click(send);
  expect(await screen.findByText("Working at IBKR")).toBeVisible();
  expect(submit).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({
    ...request, confirmed: true, preview_token: "first-preview-token", idempotency_key: expect.any(String),
  }));
});

it("shows an already-working partial exit after reopening and waits for cancellation confirmation", async () => {
  let active: OptionExitResult = { ...working, quantity: 2, filled_quantity: 1, status: "partially_filled" };
  vi.spyOn(liveApi, "optionExitStatus").mockImplementation(async () => status(active));
  const cancel = vi.spyOn(liveApi, "cancelOptionExit").mockImplementation(async () => (
    active = { ...active, status: "cancel_pending", can_cancel: false }
  ));
  card(false);
  const ticket = await screen.findByRole("region", { name: "Paper option exit" });
  expect(within(ticket).getByText("Partially filled")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Exit now" })).toBeNull();
  fireEvent.click(within(ticket).getByRole("button", { name: /Cancel working exit/ }));
  expect(cancel).not.toHaveBeenCalled();
  fireEvent.click(within(ticket).getByRole("button", { name: "Confirm cancellation" }));
  expect(await within(ticket).findByText("Cancellation pending")).toBeVisible();
  expect(cancel).toHaveBeenCalledExactlyOnceWith({ plan_id: request.plan_id, order_ref: working.order_ref, confirmed: true });
});

it("clears confirmation when exit terms change and never stages the old preview", async () => {
  vi.spyOn(liveApi, "optionExitStatus").mockResolvedValue(status());
  vi.spyOn(liveApi, "previewOptionExit").mockResolvedValue(preview());
  const submit = vi.spyOn(liveApi, "submitOptionExit");
  card();
  await showPreview();
  fireEvent.click(screen.getByRole("checkbox", { name: "Confirm this paper DAY limit exit" }));
  fireEvent.change(screen.getByLabelText("Limit credit per unit"), { target: { value: "4.35" } });
  await waitFor(() => expect(screen.queryByRole("button", { name: "Submit paper exit" })).toBeNull());
  expect(submit).not.toHaveBeenCalled();
});

it("offers no paper controls on live and keeps the verified single-contract exit", () => {
  broker.mode = "live";
  const statusCall = vi.spyOn(liveApi, "optionExitStatus");
  card(false, false);
  expect(screen.getByRole("button", { name: "Exit now" })).toBeEnabled();
  expect(screen.queryByRole("button", { name: "Manage paper exit" })).toBeNull();
  expect(statusCall).not.toHaveBeenCalled();
});

it("keeps the paper single-contract exit when the limit cannot be priced and hides management for blocked ownership", async () => {
  vi.spyOn(liveApi, "optionExitStatus").mockResolvedValue(status());
  card(false, false);
  await screen.findByRole("button", { name: "Manage paper exit" });
  expect(screen.getByRole("button", { name: "Exit now" })).toBeEnabled();
  cleanup();
  card(false, true, true);
  expect(screen.queryByRole("button", { name: "Manage paper exit" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Exit now" })).toBeNull();
});
