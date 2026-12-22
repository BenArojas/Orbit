import { useId, useState } from "react";
import { Button } from "@ui-sdk/react/button";
import type { HoldingsView } from "@/types/holdingsAnalytics";
import type { HoldingProtectionUpdate } from "@/types/workingOrderCancellation";
import { liveError, type LiveSnapshot } from "./api";
import { useHoldingActions } from "./useHoldingActions";
import { AccountStrip } from "./AccountStrip";
import { HoldingsTable, type HoldingActionProps } from "./HoldingsTable";
import { HoldingsExposure } from "./HoldingsExposure";
import { HoldingsPnlDrivers } from "./HoldingsPnlDrivers";
import { WorkingOrdersPanel } from "./WorkingOrdersPanel";
import { useWorkingOrderCancellation, type WorkingOrderCancellation } from "./useWorkingOrderCancellation";

const holdingsViews = [["positions", "Positions"], ["exposure", "Exposure"], ["pnl", "P&L drivers"]] as const;

function HoldingsViewHeader({ titleId, count, view, setView }: {
  titleId: string; count: number; view: HoldingsView; setView: (view: HoldingsView) => void;
}) {
  return <div className="live-header">
    <div>
      <h2 id={titleId}>IBKR holdings</h2>
      <p>{count} {count === 1 ? "position" : "positions"} opened outside Orbit</p>
    </div>
    <div className="live-seg" role="group" aria-label="Holdings view">
      {holdingsViews.map(([mode, label]) => <Button key={mode} aria-pressed={view === mode} onClick={() => setView(mode)}>{label}</Button>)}
    </div>
  </div>;
}

function holdingProtectionUpdates(snapshot: LiveSnapshot, cancellation: WorkingOrderCancellation) {
  const protections = new Map<number, HoldingProtectionUpdate>();
  for (const order of cancellation.pending) {
    if (order.kind === "protect") protections.set(order.conid, { phase: "pending", price: order.stop_price });
  }
  const openIds = new Set(snapshot.working_orders.map(({ order_id }) => order_id));
  for (const { order, outcome } of cancellation.resolved) {
    if (order.kind === "protect" && outcome === "cancelled" && openIds.has(order.order_id) && !protections.has(order.conid)) {
      protections.set(order.conid, { phase: "refreshing", price: order.stop_price });
    }
  }
  return protections;
}

function HoldingAccountTotals({ snapshot, protectionUpdating, refreshing }: {
  snapshot: LiveSnapshot; protectionUpdating: boolean; refreshing: boolean;
}) {
  const covered = snapshot.holdings.some((holding) => holding.protection_status === "protected"
    || (holding.protection_status === "option_defined_risk" && holding.quantity > 0 && holding.at_risk_value != null))
    || snapshot.orbit_trades.some((trade) => trade.current_stop != null);
  const uncovered = snapshot.holdings.some((holding) => holding.protection_status === "no_stop" || (holding.is_option && holding.quantity < 0));
  return <AccountStrip acct={snapshot.account_summary} covered={covered} uncovered={uncovered}
    protectionUpdating={protectionUpdating} refreshing={refreshing} />;
}

function usePositionActions(snapshot: LiveSnapshot, cancellation: WorkingOrderCancellation) {
  const [protectingConid, setProtectingConid] = useState<number | null>(null);
  const [protectStop, setProtectStop] = useState("");
  const { closeHolding, protectHolding, adoptHolding } = useHoldingActions(() => {
    setProtectingConid(null);
    setProtectStop("");
  });
  const protectionUpdates = holdingProtectionUpdates(snapshot, cancellation);
  const tableActions: HoldingActionProps = {
    connected: snapshot.connected, protectingConid, protectStop,
    setProtectingConid, setProtectStop, closeHolding, protectHolding, adoptHolding, protectionUpdates,
  };
  const errors = [["close", closeHolding.error], ["protect", protectHolding.error], ["adopt", adoptHolding.error]] as const;
  return { tableActions, errors, protectionUpdating: protectionUpdates.size > 0 };
}

export function HoldingsPanel({ snapshot, scope, refreshing = false }: { snapshot: LiveSnapshot; scope?: string; refreshing?: boolean }) {
  const [view, setView] = useState<HoldingsView>("positions");
  const titleId = useId();
  const cancellation = useWorkingOrderCancellation(snapshot, scope);
  const { tableActions, errors, protectionUpdating } = usePositionActions(snapshot, cancellation);
  const holdings = snapshot.holdings.filter((holding) => !holding.is_orbit);
  return <>
    <section className="foundation-card live-holdings" aria-labelledby={titleId}>
      <HoldingsViewHeader titleId={titleId} count={holdings.length} view={view} setView={setView} />
      {view === "positions" && <>
        <HoldingAccountTotals snapshot={snapshot} protectionUpdating={protectionUpdating} refreshing={refreshing} />
        <HoldingsTable holdings={holdings} {...tableActions} />
      </>}
      {view === "exposure" && <HoldingsExposure holdings={holdings} />}
      {view === "pnl" && <HoldingsPnlDrivers holdings={holdings} />}
      {errors.map(([action, error]) => error && <p key={action} role="alert">{liveError(error)}</p>)}
    </section>
    <WorkingOrdersPanel workingOrders={snapshot.working_orders} connected={snapshot.connected} cancellation={cancellation} />
  </>;
}
