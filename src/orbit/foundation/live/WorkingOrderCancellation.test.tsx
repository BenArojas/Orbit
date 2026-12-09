import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, expect, it, vi } from "vitest";
import { liveApi, type LiveSnapshot, type WorkingOrder } from "./api";
import { useWorkingOrderCancellation } from "./useWorkingOrderCancellation";
import { WorkingOrdersPanel } from "./WorkingOrdersPanel";

const order: WorkingOrder = {
  order_id: 1859, conid: 42, symbol: "OPEN", side: "SELL", quantity: 20, order_type: "STP",
  lmt_price: null, stop_price: 0.99, status: "Submitted", kind: "protect",
  description: "Sell stop · 20 shares at $0.99", requires_hold: true,
};

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}

function Harness({ orders, connected }: { orders: WorkingOrder[]; connected: boolean }) {
  const snapshot = { connected, working_orders: orders } as LiveSnapshot;
  const cancellation = useWorkingOrderCancellation(snapshot, "paper-preview");
  return <>
    <button onClick={() => { cancellation.cancel(order, true); cancellation.cancel(order, true); }}>Repeat hold</button>
    <WorkingOrdersPanel workingOrders={orders} connected={connected} cancellation={cancellation} />
  </>;
}

function panel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = (orders: WorkingOrder[], connected = true) => <QueryClientProvider client={client}>
    <Harness orders={orders} connected={connected} />
  </QueryClientProvider>;
  const ui = render(view([order]));
  return { update: (orders: WorkingOrder[], connected?: boolean) => ui.rerender(view(orders, connected)) };
}

afterEach(() => vi.restoreAllMocks());

it("blocks repeat stop removal and waits for an actual cancellation status through a missing working-order row", async () => {
  const request = deferred<Awaited<ReturnType<typeof liveApi.cancelWorkingOrder>>>();
  const observation = deferred<Awaited<ReturnType<typeof liveApi.workingOrderCancellationStatus>>>();
  const cancel = vi.spyOn(liveApi, "cancelWorkingOrder").mockReturnValue(request.promise);
  const lookup = vi.spyOn(liveApi, "workingOrderCancellationStatus").mockReturnValue(observation.promise);
  const { update } = panel();

  fireEvent.click(screen.getByRole("button", { name: "Repeat hold" }));
  expect(cancel).toHaveBeenCalledTimes(1);
  await waitFor(() => expect(screen.getByRole("button", { name: "Remove protective stop #1859" })).toBeDisabled());
  await act(async () => request.resolve({ order_id: 1859, kind: "protect", result: { order_id: 1859, status: "PendingCancel" } }));
  await waitFor(() => expect(lookup).toHaveBeenCalled());
  update([{ ...order, status: "PendingCancel" }]);
  fireEvent.click(screen.getByRole("button", { name: "Repeat hold" }));
  update([]);
  expect(cancel).toHaveBeenCalledTimes(1);
  expect(screen.getByText("Removal pending")).toBeVisible();
  expect(screen.queryByText(/IBKR confirmed/)).toBeNull();
  await act(async () => observation.resolve({ order_id: 1859, status: "Cancelled" }));
  expect(await screen.findByText(/IBKR confirmed removal/)).toBeVisible();
  expect(screen.getByText("No non-Orbit working orders.")).toBeVisible();
});

it("keeps a broker fill distinct from cancellation confirmation", async () => {
  vi.spyOn(liveApi, "cancelWorkingOrder").mockResolvedValue({ order_id: 1859, kind: "protect",
    result: { order_id: 1859, status: "PendingCancel" } });
  vi.spyOn(liveApi, "workingOrderCancellationStatus").mockResolvedValue({ order_id: 1859, status: "Filled" });
  panel();
  fireEvent.click(screen.getByRole("button", { name: "Repeat hold" }));
  expect(await screen.findByText(/filled before cancellation/)).toBeVisible();
  expect(screen.queryByText(/IBKR confirmed/)).toBeNull();
});

it("locks cached orders and skips status lookups while disconnected", () => {
  const cancel = vi.spyOn(liveApi, "cancelWorkingOrder");
  const lookup = vi.spyOn(liveApi, "workingOrderCancellationStatus");
  const { update } = panel();
  update([{ ...order, status: "PendingCancel" }], false);
  fireEvent.click(screen.getByRole("button", { name: "Repeat hold" }));
  expect(screen.getByRole("button", { name: "Remove protective stop #1859" })).toBeDisabled();
  expect(cancel).not.toHaveBeenCalled();
  expect(lookup).not.toHaveBeenCalled();
});
