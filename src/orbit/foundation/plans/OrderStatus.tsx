import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { RiskReducingButton } from "../safety";
import { blockNames, planError, plansApi, type OrderState, type Plan } from "./api";

const statusTitles: Record<OrderState["status"], string> = {
  not_submitted: "Not submitted",
  armed: "Armed at IBKR paper account",
  partially_filled: "Partially filled",
  open: "Position open",
  closed: "Trade closed",
  canceled: "Armed entry canceled",
  guardrail_canceled: "Canceled by guardrail",
  disconnected_at_broker: "Gateway disconnected — order may remain at IBKR",
  interrupted: "Submission interrupted — reconcile required",
  interrupted_reconciled_none: "Interrupted — no broker orders found",
  inactive: "No open entry orders",
};

export function OrderStatus({ plan, state, onUpdate }: {
  plan: Plan; state: OrderState; onUpdate: (next: OrderState) => void;
}) {
  const client = useQueryClient();
  const refresh = useMutation({
    mutationFn: () => plansApi.orderStatus(plan),
    onSuccess: (next) => {
      onUpdate(next);
      void client.invalidateQueries({ queryKey: ["plans"] });
    },
  });
  const cancel = useMutation({
    mutationFn: () => plansApi.cancelEntry(plan),
    onSuccess: (result) => {
      onUpdate(result.order_state);
      void client.invalidateQueries({ queryKey: ["plans"] });
    },
  });

  if (state.status === "not_submitted") return null;
  const isWarning = state.status === "disconnected_at_broker" || state.status === "interrupted" || state.status === "guardrail_canceled";

  return <section aria-label="Paper order status" className="plan-console" data-agent-hidden="">
    <h3>{statusTitles[state.status]}</h3>
    {state.message && (isWarning ? <p role="alert">{state.message}</p> : <p>{state.message}</p>)}
    {state.guardrail_reasons.length > 0 && (
      <ul>{state.guardrail_reasons.map((r) => <li key={r}>{blockNames[r] ?? r}</li>)}</ul>
    )}
    {state.open_orders.length > 0 && (
      <ul>{state.open_orders.map((order) => (
        <li key={order.order_ref}>{order.order_type} {order.side} {order.quantity} · {order.status} · #{order.order_id}</li>
      ))}</ul>
    )}
    {state.status === "disconnected_at_broker" && state.at_broker_refs.length > 0 && (
      <p>Tracked broker references: {state.at_broker_refs.length}. Orbit cannot cancel them until Gateway reconnects.</p>
    )}
    <div className="plan-actions">
      {state.can_cancel && !cancel.isPending && (
        <RiskReducingButton label="Cancel armed entry" onAction={() => cancel.mutate()} />
      )}
      {state.status === "disconnected_at_broker" && (
        <Button disabled>Cancel unavailable while disconnected</Button>
      )}
      <Button disabled={refresh.isPending} onClick={() => refresh.mutate()}>Refresh order status</Button>
    </div>
    {cancel.error && <p role="alert">{planError(cancel.error)}</p>}
    {refresh.error && <p role="alert">{planError(refresh.error)}</p>}
  </section>;
}
