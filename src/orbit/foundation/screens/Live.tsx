import { useState, type Dispatch, type SetStateAction } from "react";
import { Button } from "@ui-sdk/react/button";
import { RiskReducingButton } from "../safety";
import { liveError, type LiveSnapshot } from "../live/api";
import { useLiveSnapshot } from "../live/useLiveSnapshot";
import { OrbitTradeCard } from "../live/OrbitTradeCard";
import { CatchUpCard } from "../live/CatchUpCard";
import { HoldingsPanel } from "../live/HoldingsPanel";
import { PortfolioRiskCard } from "../live/PortfolioRiskCard";
import { useLiveActions } from "../live/useLiveActions";
import { useLiveShortcuts, type WidenState } from "../live/useLiveShortcuts";
import { useCatchUpVisibility } from "../live/useCatchUpVisibility";
import { AgentCheckIns } from "../agent/AgentCheckIns";
import "../live/live.css";

function LiveHeader({ fetching, connected, flattenPending, onToggleAway, onRefresh, onFlatten }: {
  fetching: boolean;
  connected: boolean | undefined;
  flattenPending: boolean;
  onToggleAway: () => void;
  onRefresh: () => void;
  onFlatten: () => void;
}) {
  return <header className="live-header screen-heading">
    <div>
      <h1>Manage with a plan.</h1>
      <p>One-click protection (<kbd>T</kbd> tighten · <kbd>L</kbd> stop to entry · <kbd>⇧E</kbd> exit · <kbd>⇧F</kbd> flatten Orbit trades). Risk-adding actions require a 0.4 s hold.</p>
    </div>
    <div className="live-header-actions" data-agent-hidden="">
      <Button onClick={onToggleAway}>While you were away</Button>
      <Button disabled={fetching} onClick={onRefresh}>Refresh</Button>
      <RiskReducingButton
        disabled={!connected || flattenPending}
        label="Flatten Orbit trades"
        onAction={() => { if (connected) onFlatten(); }}
      />
    </div>
  </header>;
}

function LiveTrades({ snapshot, widenState, setWidenState }: {
  snapshot: LiveSnapshot;
  widenState: WidenState | null;
  setWidenState: Dispatch<SetStateAction<WidenState | null>>;
}) {
  return <>
    {snapshot.orbit_trades.length === 0 ? (
      <section className="foundation-card">
        <h2>No active Orbit trades</h2>
        <p>Submit or arm a plan from Plans to manage it here. Your other IBKR holdings appear below.</p>
      </section>
    ) : (
      snapshot.orbit_trades.map((trade) => (
        <OrbitTradeCard
          key={trade.plan_id}
          trade={trade}
          widenOpen={widenState?.planId === trade.plan_id}
          widenPrefill={widenState?.planId === trade.plan_id ? widenState.prefill : undefined}
          setWiden={(open, prefill) => setWidenState(open ? { planId: trade.plan_id, prefill } : null)}
        />
      ))
    )}
    <PortfolioRiskCard enabled={snapshot.connected} />
    <HoldingsPanel snapshot={snapshot} />
  </>;
}

function LiveCatchUp({ snapshot, close }: { snapshot: LiveSnapshot; close: () => void }) {
  return <CatchUpCard catchUp={snapshot.catch_up} close={close} />;
}

function DisconnectBanner({ message }: { message: string | null }) {
  return <section role="alert" className="live-disconnect-banner" aria-label="Gateway disconnected">
    <strong>Gateway disconnected</strong>
    <p>{message}</p>
  </section>;
}

export default function Live() {
  const [widenState, setWidenState] = useState<WidenState | null>(null);

  const live = useLiveSnapshot();

  const snapshot = live.data;
  const primaryTrade = snapshot?.orbit_trades.find((t) => t.status !== "closed") ?? snapshot?.orbit_trades[0];

  const actions = useLiveActions();
  const { flattenOrbit } = actions;
  useLiveShortcuts({ snapshot, primaryTrade, actions, setWidenState });
  const { setAwayOpen, setDismissedUnmatchedSig, unmatchedSig, showCatchUp } = useCatchUpVisibility(snapshot);

  return <div className="workspace-content live-workspace">
    <p id="hold-help" className="sr-only">Hold the mouse button, Space, or Enter for 400 milliseconds to confirm a risk-adding action. Releasing, losing focus, or changing the stop cancels the hold.</p>
    <LiveHeader
      fetching={live.isFetching}
      connected={snapshot?.connected}
      flattenPending={flattenOrbit.isPending}
      onToggleAway={() => setAwayOpen((open) => !open)}
      onRefresh={() => void live.refetch()}
      onFlatten={() => flattenOrbit.mutate()}
    />

    {live.error && <p role="alert">{liveError(live.error)}</p>}
    {flattenOrbit.error && <p role="alert">{liveError(flattenOrbit.error)}</p>}

    {snapshot && !snapshot.connected && <DisconnectBanner message={snapshot.disconnected_message} />}

    {snapshot && showCatchUp && <LiveCatchUp snapshot={snapshot} close={() => {
      setAwayOpen(false);
      if (unmatchedSig) setDismissedUnmatchedSig(unmatchedSig);
    }} />}

    {live.isPending && <p>Loading live trades and holdings…</p>}

    <AgentCheckIns active={Boolean(snapshot?.connected && snapshot.orbit_trades.length)} />
    {snapshot && <LiveTrades snapshot={snapshot} widenState={widenState} setWidenState={setWidenState} />}
  </div>;
}
