import { useEffect } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { WorkingOrderCancellationOutcome } from "@/types/workingOrderCancellation";
import { liveApi, type LiveSnapshot, type WorkingOrder } from "./api";
import { LIVE_KEY } from "./liveKeys";

interface TrackedCancellation {
  order: WorkingOrder;
  phase: "submitting" | "awaiting" | "failed" | WorkingOrderCancellationOutcome;
  error?: unknown;
}

type CancellationLedger = Record<number, TrackedCancellation>;
const emptyLedger: CancellationLedger = {};
const workingStatuses = new Set(["presubmitted", "submitted", "pendingsubmit", "apipending"]);

export interface WorkingOrderCancellation {
  pending: readonly WorkingOrder[];
  resolved: readonly { order: WorkingOrder; outcome: WorkingOrderCancellationOutcome }[];
  error: unknown;
  cancel(order: WorkingOrder, hold: boolean): void;
}

function statusKey(status: string | null | undefined): string {
  return (status ?? "").toLowerCase().replace(/[^a-z]/g, "");
}

export function isCancellationPending(status: string): boolean {
  return statusKey(status) === "pendingcancel";
}

function terminalStatus(status: string | null | undefined): WorkingOrderCancellationOutcome | null {
  const normalized = statusKey(status);
  if (["cancelled", "apicancelled", "canceled", "apicanceled"].includes(normalized)) return "cancelled";
  if (normalized === "filled") return "filled";
  if (["inactive", "rejected"].includes(normalized)) return "inactive";
  return null;
}

function updateFromStatus(entry: TrackedCancellation, status: string | null): TrackedCancellation {
  const terminal = terminalStatus(status);
  if (terminal) return { order: entry.order, phase: terminal };
  if (entry.error && workingStatuses.has(statusKey(status))) return { ...entry, phase: "failed" };
  return entry;
}

function appendBrokerPending(ledger: CancellationLedger, orders: WorkingOrder[]): CancellationLedger {
  const pending = orders.filter((order) => isCancellationPending(order.status)
    && (!ledger[order.order_id] || ledger[order.order_id].phase === "failed"));
  if (!pending.length) return ledger;
  return { ...ledger, ...Object.fromEntries(pending.map((order) => [order.order_id, { order, phase: "awaiting" }])) };
}

function cancellationView(ledger: CancellationLedger) {
  const pending: WorkingOrder[] = [];
  const resolved: WorkingOrderCancellation["resolved"][number][] = [];
  let error: unknown;
  for (const entry of Object.values(ledger)) {
    const terminal = terminalStatus(entry.phase);
    if (terminal) resolved.push({ order: entry.order, outcome: terminal });
    if (entry.phase === "submitting" || entry.phase === "awaiting") pending.push(entry.order);
    if (entry.error) error = entry.error;
  }
  return { pending, resolved, error };
}

export function useWorkingOrderCancellation(snapshot: LiveSnapshot, scope?: string): WorkingOrderCancellation {
  const client = useQueryClient();
  const key = ["working-order-cancellation", scope] as const;
  const { data: tracked } = useQuery({ queryKey: key, queryFn: () => emptyLedger, enabled: false });
  const ledger = appendBrokerPending(tracked ?? emptyLedger, snapshot.working_orders);
  useEffect(() => {
    if (snapshot.connected) client.setQueryData<CancellationLedger>(["working-order-cancellation", scope], (prev) =>
      appendBrokerPending(prev ?? emptyLedger, snapshot.working_orders));
  }, [client, scope, snapshot.connected, snapshot.working_orders]);

  const awaiting = Object.values(ledger).filter(({ phase }) => phase === "awaiting").map(({ order }) => order.order_id);
  useObserveCancellations(awaiting, snapshot.connected, scope);
  const cancel = (order: WorkingOrder, hold: boolean) => {
    if (!snapshot.connected || (order.requires_hold && !hold) || isCancellationPending(order.status)) return;
    const current = client.getQueryData<CancellationLedger>(key) ?? emptyLedger;
    if (current[order.order_id] && current[order.order_id].phase !== "failed") return;
    client.setQueryData<CancellationLedger>(key, { ...current, [order.order_id]: { order, phase: "submitting" } });
    void requestCancellation(order, hold).then((entry) => {
      client.setQueryData<CancellationLedger>(key, (prev) => ({ ...prev, [order.order_id]: entry }));
      void client.invalidateQueries({ queryKey: LIVE_KEY });
      if (terminalStatus(entry.phase)) void client.invalidateQueries({ queryKey: ["portfolio", "risk"] });
    });
  };
  return { ...cancellationView(ledger), cancel };
}

async function requestCancellation(order: WorkingOrder, hold: boolean): Promise<TrackedCancellation> {
  try {
    const result = await liveApi.cancelWorkingOrder(order.order_id, hold);
    const outcome = terminalStatus(result.result?.status);
    return { order, phase: outcome ?? "awaiting" };
  } catch (error) {
    return { order, phase: "awaiting", error };
  }
}

function useObserveCancellations(ids: number[], enabled: boolean, scope: string | undefined): void {
  const client = useQueryClient();
  const { data } = useQuery({
    queryKey: ["working-order-cancellation-status", scope, ids],
    queryFn: ({ signal }) => Promise.allSettled(ids.map((id) => liveApi.workingOrderCancellationStatus(id, signal))),
    enabled: enabled && ids.length > 0,
    retry: false,
    refetchInterval: 2000,
  });
  useEffect(() => {
    if (!data || !enabled) return;
    const key = ["working-order-cancellation", scope] as const;
    const current = client.getQueryData<CancellationLedger>(key) ?? emptyLedger;
    const updates = { ...current };
    let changed = false;
    for (const result of data) {
      if (result.status !== "fulfilled") continue;
      const entry = current[result.value.order_id];
      if (!entry || entry.phase !== "awaiting") continue;
      const next = updateFromStatus(entry, result.value.status);
      if (next === entry) continue;
      updates[result.value.order_id] = next;
      changed = true;
    }
    if (!changed) return;
    client.setQueryData(key, updates);
    void client.invalidateQueries({ queryKey: LIVE_KEY });
    void client.invalidateQueries({ queryKey: ["portfolio", "risk"] });
  }, [client, data, enabled, scope]);
}
