import { Button } from "@ui-sdk/react/button";
import { RiskAddingButton, RiskReducingButton } from "../safety";
import { type WorkingOrder, liveError } from "./api";
import type { WorkingOrderCancellation } from "./useWorkingOrderCancellation";

function OrderAction({ order, pending, connected, cancel }: {
  order: WorkingOrder; pending: boolean; connected: boolean; cancel: WorkingOrderCancellation["cancel"];
}) {
  const label = order.requires_hold ? `Remove protective stop #${order.order_id}` : `Cancel entry #${order.order_id}`;
  if (pending || !connected) return <Button disabled>{label}</Button>;
  if (!order.requires_hold) return <RiskReducingButton label={label} onAction={() => cancel(order, false)} />;
  return <RiskAddingButton label={label} revision={`${order.order_id}:${order.stop_price ?? ""}:${order.status}`}
    onAction={() => cancel(order, true)} />;
}

function WorkingOrderRow({ order, connected, pending, cancel }: {
  order: WorkingOrder; connected: boolean; pending: boolean; cancel: WorkingOrderCancellation["cancel"];
}) {
  return <tr data-cancellation-pending={pending || undefined}>
    <th scope="row">{order.symbol}</th>
    <td><strong>{order.description}</strong><small className="live-cell-detail live-mono">Order #{order.order_id}</small></td>
    <td>
      {pending ? <span className="live-warn-badge">{order.requires_hold ? "Removal pending" : "Cancellation pending"}</span>
        : <span className="live-order-status">{order.status || "Unavailable"}</span>}
      {pending && <small className="live-cell-detail">IBKR status: {order.status || "Unavailable"}</small>}
    </td>
    <td>
      <OrderAction order={order} connected={connected} pending={pending} cancel={cancel} />
      {pending && <small className="live-cell-detail">Waiting for IBKR to confirm cancellation.</small>}
    </td>
  </tr>;
}

function CancellingOrderResults({ resolved }: { resolved: WorkingOrderCancellation["resolved"] }) {
  if (!resolved.length) return null;
  return <ul className="live-order-results" aria-live="polite">
    {resolved.slice(-3).reverse().map(({ order, outcome }) => <li key={order.order_id} className="live-order-result">
      {outcome === "cancelled" && <strong>IBKR confirmed {order.requires_hold
        ? `removal of ${order.symbol}’s protective stop (#${order.order_id}).`
        : `cancellation of the ${order.symbol} entry order (#${order.order_id}).`}</strong>}
      {outcome === "filled" && <strong>{order.symbol} order #{order.order_id} filled before cancellation.</strong>}
      {outcome === "inactive" && <strong>IBKR marked {order.symbol} order #{order.order_id} inactive. Cancellation was not confirmed.</strong>}
    </li>)}
  </ul>;
}

function visibleWorkingOrders(workingOrders: WorkingOrder[], cancellation: WorkingOrderCancellation) {
  const resolved = new Set(cancellation.resolved.map(({ order }) => order.order_id));
  const orders = [...workingOrders];
  for (const order of cancellation.pending) {
    if (!orders.some(({ order_id }) => order_id === order.order_id)) orders.push(order);
  }
  return orders.filter(({ order_id }) => !resolved.has(order_id));
}

export function WorkingOrdersPanel({ workingOrders, connected, cancellation }: {
  workingOrders: WorkingOrder[]; connected: boolean; cancellation: WorkingOrderCancellation;
}) {
  const orders = visibleWorkingOrders(workingOrders, cancellation);
  const pending = new Set(cancellation.pending.map(({ order_id }) => order_id));
  return <section className="foundation-card live-working-orders" aria-label="Working orders" data-agent-hidden="">
    <h2>Working orders</h2>
    <p>Orders resting at IBKR. Removing a protective stop requires a 0.4 s hold.</p>
    <CancellingOrderResults resolved={cancellation.resolved} />
    {orders.length === 0 ? <p className="live-orders-empty">No non-Orbit working orders.</p> : (
      <div className="live-table-wrap">
        <table className="live-table live-order-table">
          <thead><tr>
            <th scope="col">Symbol</th><th scope="col">Broker order</th>
            <th scope="col">Status</th><th scope="col">Action</th>
          </tr></thead>
          <tbody>
            {orders.map((order) => (
              <WorkingOrderRow key={order.order_id} order={order} connected={connected}
                pending={pending.has(order.order_id)} cancel={cancellation.cancel} />
            ))}
          </tbody>
        </table>
      </div>
    )}
    {cancellation.error != null && <p role="alert">{liveError(cancellation.error)}</p>}
  </section>;
}
