import { useState, type Dispatch, type SetStateAction } from "react";
import { Link } from "react-router-dom";
import { Button } from "@ui-sdk/react/button";
import { usePaperBrokerStatus } from "@/hooks/usePaperBrokerConnection";
import { RiskReducingButton } from "../safety";
import { liveError, type LiveSnapshot } from "../live/api";
import { useLiveSnapshot } from "../live/useLiveSnapshot";
import { accountSnapshotScope, isLiveBrokerConnection, useCachedAccountSnapshot } from "../live/useCachedAccountSnapshot";
import { OrbitTradeCard } from "../live/OrbitTradeCard";
import { CatchUpCard } from "../live/CatchUpCard";
import { HoldingsPanel } from "../live/HoldingsPanel";
import { PortfolioRiskCard } from "../live/PortfolioRiskCard";
import { useLiveActions } from "../live/useLiveActions";
import { useLiveShortcuts, type WidenState } from "../live/useLiveShortcuts";
import { useCatchUpVisibility } from "../live/useCatchUpVisibility";
import { AgentCheckIns } from "../agent/AgentCheckIns";
import "../live/live.css";

function LiveHeader({ fetching, connected, awayOpen, flattenPending, onToggleAway, onRefresh, onFlatten }: {
  fetching: boolean;
  connected: boolean;
  awayOpen: boolean;
  flattenPending: boolean;
  onToggleAway: () => void;
  onRefresh: () => void;
  onFlatten: () => void;
}) {
  return <header className="live-header screen-heading">
    <div>
      <h1>Live</h1>
      <p><kbd>T</kbd> Tighten · <kbd>L</kbd> Stop to entry · <kbd>⇧E</kbd> Exit · <kbd>⇧F</kbd> Flatten Orbit trades</p>
    </div>
    <div className="live-header-tools">
      <div className="live-header-actions" data-agent-hidden="">
        <Button aria-expanded={awayOpen} onClick={onToggleAway}>While you were away</Button>
        <Button disabled={fetching} onClick={onRefresh}>Refresh</Button>
        <RiskReducingButton disabled={!connected || flattenPending} label="Flatten Orbit trades" onAction={onFlatten} />
      </div>
      <p>Risk-adding actions require a 0.4 s hold.</p>
    </div>
  </header>;
}

function LiveTrades({ snapshot, widenState, setWidenState }: {
  snapshot: LiveSnapshot;
  widenState: WidenState | null;
  setWidenState: Dispatch<SetStateAction<WidenState | null>>;
}) {
  if (!snapshot.connected) return null;
  if (snapshot.orbit_trades.length === 0) return <section className="foundation-card live-no-trades">
    <h2>No active Orbit trades</h2>
    <p>Submitted or armed plans appear here.</p>
    <Link to="/plans">Go to Plans</Link>
  </section>;
  return <>{snapshot.orbit_trades.map((trade) => (
    <OrbitTradeCard key={trade.plan_id} trade={trade}
      widenOpen={widenState?.planId === trade.plan_id}
      widenPrefill={widenState?.planId === trade.plan_id ? widenState.prefill : undefined}
      setWiden={(open, prefill) => setWidenState(open ? { planId: trade.plan_id, prefill } : null)} />
  ))}</>;
}

function DisconnectBanner({ message, cached, brokerDisconnected }: {
  message: string | null; cached: boolean; brokerDisconnected: boolean;
}) {
  const title = brokerDisconnected ? "Gateway disconnected" : "Current account data unavailable";
  return <section role="alert" className="live-disconnect-banner" aria-label={title}>
    <strong>{title}</strong>
    {message && <p>{message}</p>}
    {cached && <p>Showing the last connected snapshot. Refresh after reconnecting to resume order actions.</p>}
  </section>;
}

function useLiveWorkspace() {
  const { sidecar, status: broker } = usePaperBrokerStatus();
  const brokerData = broker.isError ? undefined : broker.data;
  const scope = accountSnapshotScope(brokerData);
  const cached = useCachedAccountSnapshot(brokerData);
  const available = brokerData?.connected === true;
  const { query: live, currentSnapshot } = useLiveSnapshot(scope, available, isLiveBrokerConnection(brokerData));
  const active = available && currentSnapshot?.connected === true ? currentSnapshot : undefined;
  const offline = available && currentSnapshot?.connected === false ? currentSnapshot : undefined;
  const unavailable = brokerData?.connected === false || broker.isError || sidecar.status === "error" || live.isError || offline != null;
  const cachedView = unavailable && cached != null;
  const snapshot = active ?? (cachedView ? { ...cached.snapshot, connected: false } : offline);
  const refresh = () => {
    void broker.refetch();
    if (available) void live.refetch();
  };
  return {
    active, snapshot, cachedView, unavailable, refresh,
    fetching: live.isFetching || broker.isFetching,
    loading: !currentSnapshot && !unavailable,
    error: live.error,
    scope: scope ?? (cachedView ? cached.scope : undefined),
    brokerDisconnected: brokerData?.connected === false || offline != null,
    disconnectedMessage: offline?.disconnected_message
      ?? (brokerData?.connected === false ? "Stops and targets already at IBKR keep working." : null),
  };
}

export default function Live() {
  const [widenState, setWidenState] = useState<WidenState | null>(null);
  const live = useLiveWorkspace();
  const { active, snapshot } = live;
  const actions = useLiveActions();
  const { flattenOrbit } = actions;
  const primaryTrade = active?.orbit_trades.find((trade) => trade.status !== "closed") ?? active?.orbit_trades[0];
  useLiveShortcuts({ snapshot: active, primaryTrade, actions, setWidenState });
  const catchUp = useCatchUpVisibility(snapshot);
  const closeCatchUp = () => {
    catchUp.setAwayOpen(false);
    if (catchUp.unmatchedSig) catchUp.setDismissedUnmatchedSig(catchUp.unmatchedSig);
  };
  return <div className="workspace-content live-workspace">
    <p id="hold-help" className="sr-only">Hold the mouse button, Space, or Enter for 400 milliseconds to confirm a risk-adding action. Releasing, losing focus, or changing the stop cancels the hold.</p>
    <LiveHeader fetching={live.fetching} connected={Boolean(active)} awayOpen={catchUp.showCatchUp}
      flattenPending={flattenOrbit.isPending} onToggleAway={() => catchUp.setAwayOpen((open) => !open)}
      onRefresh={live.refresh} onFlatten={() => { if (active) flattenOrbit.mutate(); }} />
    {live.error && <p role="alert">{liveError(live.error)}</p>}
    {flattenOrbit.error && <p role="alert">{liveError(flattenOrbit.error)}</p>}
    {live.unavailable && <DisconnectBanner message={live.disconnectedMessage} cached={live.cachedView} brokerDisconnected={live.brokerDisconnected} />}
    {snapshot && catchUp.showCatchUp && <CatchUpCard catchUp={snapshot.catch_up} close={closeCatchUp} cached={live.cachedView} />}
    {live.loading && <p>Loading live trades and holdings…</p>}
    <AgentCheckIns active={Boolean(active?.orbit_trades.length)} />
    {snapshot && <LiveTrades snapshot={snapshot} widenState={widenState} setWidenState={setWidenState} />}
    <PortfolioRiskCard enabled={Boolean(active)} scope={live.scope} showCached={live.cachedView} />
    {snapshot && <HoldingsPanel snapshot={snapshot} scope={live.scope} refreshing={live.fetching} />}
  </div>;
}
