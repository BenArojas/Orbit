import { RiskAddingButton, RiskReducingButton } from "../safety";
import { liveError, type WorkingOrder } from "./api";

type CancelWorking = { isPending: boolean; error: unknown; mutate: (args: { order: WorkingOrder; hold: boolean }) => void };

function WorkingOrderRow({ order, connected, cancelWorking }: {
  order: WorkingOrder;
  connected: boolean;
  cancelWorking: CancelWorking;
}) {
  return <tr>
    <td><strong>{order.symbol}</strong></td>
    <td>{order.description}</td>
    <td className="live-mono">{order.status}</td>
    <td>
      {order.requires_hold ? (
        <RiskAddingButton
          label={`Remove protective stop #${order.order_id}`}
          revision={`${order.order_id}:${order.stop_price ?? ""}:${order.status}`}
          onAction={() => cancelWorking.mutate({ order, hold: true })}
        />
      ) : (
        <RiskReducingButton
          disabled={!connected || cancelWorking.isPending}
          label={`Cancel entry #${order.order_id}`}
          onAction={() => cancelWorking.mutate({ order, hold: false })}
        />
      )}
    </td>
  </tr>;
}

export function WorkingOrdersPanel({ workingOrders, connected, cancelWorking }: {
  workingOrders: WorkingOrder[];
  connected: boolean;
  cancelWorking: CancelWorking;
}) {
  return <section className="foundation-card" aria-label="Working orders" data-agent-hidden="">
    <h2>Working orders</h2>
    <p>Non-Orbit orders resting at IBKR. Canceling an entry order is one click; removing a protective stop adds risk and requires a 0.4 s hold.</p>
    {workingOrders.length === 0 ? <p>No non-Orbit working orders.</p> : (
      <div className="live-table-wrap">
        <table className="live-table">
          <thead>
            <tr><th>Symbol</th><th>Order</th><th>Status</th><th>Action</th></tr>
          </thead>
          <tbody>
            {workingOrders.map((order) => (
              <WorkingOrderRow key={order.order_id} order={order} connected={connected} cancelWorking={cancelWorking} />
            ))}
          </tbody>
        </table>
      </div>
    )}
    {cancelWorking.error != null && <p role="alert">{liveError(cancelWorking.error)}</p>}
  </section>;
}
