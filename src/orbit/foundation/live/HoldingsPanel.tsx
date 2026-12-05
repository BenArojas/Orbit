import { useMemo, useState } from "react";
import { Button } from "@ui-sdk/react/button";
import { liveError, type LiveSnapshot } from "./api";
import { layoutTreemap } from "./treemapLayout";
import { sortLeaders, type LeaderSort, type ViewMode } from "./holdingsDisplay";
import { useHoldingActions } from "./useHoldingActions";
import { AccountStrip } from "./AccountStrip";
import { HoldingsTable, type HoldingActionProps } from "./HoldingsTable";
import { HoldingsTreemap } from "./HoldingsTreemap";
import { HoldingsLeaders } from "./HoldingsLeaders";
import { WorkingOrdersPanel } from "./WorkingOrdersPanel";

function HoldingsViewHeader({ view, setView }: { view: ViewMode; setView: (view: ViewMode) => void }) {
  return <div className="live-header">
    <div>
      <h2>Everything else you hold</h2>
      <p>Positions Orbit did not open, from IB Gateway. Flatten Orbit trades never closes these; close them individually.</p>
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

export function HoldingsPanel({ snapshot }: { snapshot: LiveSnapshot }) {
  const [view, setView] = useState<ViewMode>("list");
  const [sort, setSort] = useState<LeaderSort>("pct");
  const [protectingConid, setProtectingConid] = useState<number | null>(null);
  const [protectStop, setProtectStop] = useState("");

  const { closeHolding, protectHolding, adoptHolding, cancelWorking } = useHoldingActions(() => {
    setProtectingConid(null);
    setProtectStop("");
  });

  const otherHoldings = useMemo(() => snapshot.holdings.filter((h) => !h.is_orbit), [snapshot.holdings]);
  const treeBoxes = useMemo(() => layoutTreemap(snapshot.holdings, 640, 260), [snapshot.holdings]);
  const sortedLeaders = useMemo(() => sortLeaders(snapshot.holdings, sort), [snapshot.holdings, sort]);

  const acct = snapshot.account_summary;
  const totalValue = snapshot.holdings.reduce((sum, h) => sum + Math.max(0, Number(h.market_value ?? "0")), 0);

  const tableActions: HoldingActionProps = {
    connected: snapshot.connected, protectingConid, protectStop,
    setProtectingConid, setProtectStop, closeHolding, protectHolding, adoptHolding,
  };

  return <>
    <section className="foundation-card" aria-label="Everything else you hold">
      <HoldingsViewHeader view={view} setView={setView} />
      <AccountStrip acct={acct} />
      {view === "list" && <HoldingsTable holdings={otherHoldings} {...tableActions} />}
      {view === "treemap" && <HoldingsTreemap treeBoxes={treeBoxes} holdings={snapshot.holdings} totalValue={totalValue} />}
      {view === "leaders" && <HoldingsLeaders sort={sort} setSort={setSort} sortedLeaders={sortedLeaders} />}
      {closeHolding.error && <p role="alert">{liveError(closeHolding.error)}</p>}
      {protectHolding.error && <p role="alert">{liveError(protectHolding.error)}</p>}
      {adoptHolding.error && <p role="alert">{liveError(adoptHolding.error)}</p>}
    </section>
    <WorkingOrdersPanel workingOrders={snapshot.working_orders} connected={snapshot.connected} cancelWorking={cancelWorking} />
  </>;
}
