import { useMemo, useState } from "react";
import { Button } from "@ui-sdk/react/button";
import type { HoldingProtectionUpdate } from "@/types/workingOrderCancellation";
import { liveError, type LiveSnapshot } from "./api";
import { layoutTreemap } from "./treemapLayout";
import { sortLeaders, type LeaderSort, type ViewMode } from "./holdingsDisplay";
import { useHoldingActions } from "./useHoldingActions";
import { AccountStrip } from "./AccountStrip";
import { HoldingsTable, type HoldingActionProps } from "./HoldingsTable";
import { HoldingsTreemap } from "./HoldingsTreemap";
import { HoldingsLeaders } from "./HoldingsLeaders";
import { WorkingOrdersPanel } from "./WorkingOrdersPanel";
import { useWorkingOrderCancellation, type WorkingOrderCancellation } from "./useWorkingOrderCancellation";

function HoldingsViewHeader({ view, setView }: { view: ViewMode; setView: (view: ViewMode) => void }) {
  return <div className="live-header">
    <div>
      <h2>Everything else you hold</h2>
      <p>IBKR holdings opened outside Orbit. To close one, use the action on its row.</p>
    </div>
    <div className="live-seg" role="group" aria-label="Holdings view">
      {(["list", "treemap", "leaders"] as const).map((mode) => (
        <Button key={mode} aria-pressed={view === mode} onClick={() => setView(mode)}>
          {mode === "list" ? "List" : mode === "treemap" ? "Treemap" : "Leaders"}
        </Button>
      ))}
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

export function HoldingsPanel({ snapshot, scope }: { snapshot: LiveSnapshot; scope?: string }) {
  const [view, setView] = useState<ViewMode>("list");
  const [sort, setSort] = useState<LeaderSort>("pct");
  const [protectingConid, setProtectingConid] = useState<number | null>(null);
  const [protectStop, setProtectStop] = useState("");

  const { closeHolding, protectHolding, adoptHolding } = useHoldingActions(() => {
    setProtectingConid(null);
    setProtectStop("");
  });
  const cancellation = useWorkingOrderCancellation(snapshot, scope);
  const protectionUpdates = holdingProtectionUpdates(snapshot, cancellation);

  const otherHoldings = useMemo(() => snapshot.holdings.filter((h) => !h.is_orbit), [snapshot.holdings]);
  const treeBoxes = useMemo(() => layoutTreemap(snapshot.holdings, 640, 260), [snapshot.holdings]);
  const sortedLeaders = useMemo(() => sortLeaders(snapshot.holdings, sort), [snapshot.holdings, sort]);

  const acct = snapshot.account_summary;
  const totalValue = snapshot.holdings.reduce((sum, h) => sum + Math.max(0, Number(h.market_value ?? "0")), 0);

  const tableActions: HoldingActionProps = {
    connected: snapshot.connected, protectingConid, protectStop,
    setProtectingConid, setProtectStop, closeHolding, protectHolding, adoptHolding, protectionUpdates,
  };
  const covered = snapshot.holdings.some((holding) => holding.protection_status !== "no_stop")
    || snapshot.orbit_trades.some((trade) => trade.current_stop != null);
  const uncovered = snapshot.holdings.some((holding) => holding.protection_status === "no_stop");

  return <>
    <section className="foundation-card" aria-label="Everything else you hold">
      <HoldingsViewHeader view={view} setView={setView} />
      <AccountStrip acct={acct} covered={covered} uncovered={uncovered} protectionUpdating={protectionUpdates.size > 0} />
      {view === "list" && <HoldingsTable holdings={otherHoldings} {...tableActions} />}
      {view === "treemap" && <HoldingsTreemap treeBoxes={treeBoxes} holdings={snapshot.holdings} totalValue={totalValue} />}
      {view === "leaders" && <HoldingsLeaders sort={sort} setSort={setSort} sortedLeaders={sortedLeaders} />}
      {closeHolding.error && <p role="alert">{liveError(closeHolding.error)}</p>}
      {protectHolding.error && <p role="alert">{liveError(protectHolding.error)}</p>}
      {adoptHolding.error && <p role="alert">{liveError(adoptHolding.error)}</p>}
    </section>
    <WorkingOrdersPanel workingOrders={snapshot.working_orders} connected={snapshot.connected} cancellation={cancellation} />
  </>;
}
