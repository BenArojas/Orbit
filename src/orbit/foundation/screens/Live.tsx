import { useCallback, useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { toast } from "sonner";
import { isTyping, RiskReducingButton, useTradeShortcuts } from "../safety";
import { plansApi } from "../plans/api";
import { fmtMoney, fmtSignedMoney, liveApi, liveError, type LiveOrbitTrade } from "../live/api";
import { StopRail } from "../live/StopRail";
import { WidenInline } from "../live/WidenInline";
import { TargetFork } from "../live/TargetFork";
import { CatchUpCard } from "../live/CatchUpCard";
import { HoldingsPanel } from "../live/HoldingsPanel";
import "../live/live.css";

const LIVE_KEY = ["live-snapshot"] as const;

function OrbitTradeCard({ trade, widenOpen, widenPrefill, setWiden }: {
  trade: LiveOrbitTrade;
  widenOpen: boolean;
  widenPrefill?: string;
  setWiden: (open: boolean, prefill?: string) => void;
}) {
  const client = useQueryClient();
  const [keepWaitingNote, setKeepWaitingNote] = useState(false);

  const tighten = useMutation({
    mutationFn: (newStop?: string) => liveApi.tighten(trade.plan_id, newStop),
    onSuccess: async (res) => {
      toast.success(`Stop tightened to $${res.new_stop}.`);
      await client.invalidateQueries({ queryKey: LIVE_KEY });
    },
  });
  const lockStop = useMutation({
    mutationFn: () => liveApi.stopToEntry(trade.plan_id),
    onSuccess: async (res) => {
      toast.success(`Stop moved to entry ($${res.new_stop}).`);
      await client.invalidateQueries({ queryKey: LIVE_KEY });
    },
  });
  const exitTrade = useMutation({
    mutationFn: () => liveApi.exitTrade(trade.plan_id),
    onSuccess: async (res) => {
      toast.info(`Market exit submitted for ${res.quantity} ${trade.symbol}.`);
      await client.invalidateQueries({ queryKey: LIVE_KEY });
    },
  });
  const cancelRemainder = useMutation({
    mutationFn: () => liveApi.cancelRemainder(trade.plan_id),
    onSuccess: async () => {
      toast.info(`Canceled unfilled remainder on ${trade.symbol}.`);
      await client.invalidateQueries({ queryKey: LIVE_KEY });
    },
  });
  const cancelArmed = useMutation({
    mutationFn: () => plansApi.cancelEntry({ id: trade.plan_id, revision: trade.revision, draft: {} as never, created_at: "" }),
    onSuccess: async () => {
      toast.info(`Canceled armed entry on ${trade.symbol}.`);
      await client.invalidateQueries({ queryKey: LIVE_KEY });
    },
  });

  const pnlNum = Number(trade.total_pnl ?? "0");
  const worstNum = Number(trade.worst_case ?? "0");
  const isOption = trade.instrument === "option";

  return <article className="foundation-card" aria-label={`Live trade ${trade.symbol}`} data-agent-hidden="">
    <div className="live-header">
      <div>
        <div className="live-header-actions">
          <span className="foundation-badge">{trade.status}</span>
          <span className="foundation-badge">{trade.horizon === "intraday" ? "Intraday" : "Swing"}</span>
          {isOption && <span className="live-opt-badge">Option</span>}
          {trade.time_exit && <span className="foundation-badge live-mono">Auto-exit {trade.time_exit}</span>}
        </div>
        <h2 style={{ marginTop: 8, marginBottom: 4 }}>
          {trade.symbol}{isOption ? ` · ${trade.right ?? ""} ${trade.strike ?? ""} · exp ${trade.expiry ?? "—"}` : ""} · rev {trade.revision}
        </h2>
      </div>
    </div>

    {trade.partial_fill && (
      <section className="foundation-card live-partial" aria-label="Partial fill">
        <div>
          <h3>Only part of your order filled</h3>
          <p>
            Filled <strong className="live-mono">{trade.partial_fill.filled}</strong> of {trade.partial_fill.total} shares
            {trade.avg_entry ? ` at $${trade.avg_entry}` : ""}. {trade.partial_fill.unfilled} still waiting.
            Actual risk right now is <strong className="live-mono">{fmtMoney(trade.partial_fill.actual_risk)}</strong> (planned {fmtMoney(trade.partial_fill.planned_risk)}).
          </p>
          {keepWaitingNote && <p>Keeping the remaining order working. You can cancel the rest anytime with one click or <kbd>C</kbd>.</p>}
        </div>
        <div className="live-actions" style={{ marginTop: 0 }}>
          <Button onClick={() => setKeepWaitingNote(true)}>Keep waiting</Button>
          {trade.partial_fill.can_cancel_remainder && (
            <RiskReducingButton disabled={cancelRemainder.isPending} label="Cancel the rest" onAction={() => cancelRemainder.mutate()} />
          )}
        </div>
      </section>
    )}

    <div className="live-trade-grid">
      <div>
        <div className="live-trade-top">
          <div>
            <span>{trade.status === "closed" ? "Result" : "Right now"}</span>
            <div className={`live-pnl-big live-mono ${pnlNum >= 0 ? "live-up" : "live-down"}`}>
              {fmtSignedMoney(trade.total_pnl)}
            </div>
            <p className="live-mono">
              {trade.open_quantity} {isOption ? "contracts" : "shares"} open
              {trade.avg_entry ? ` · avg $${trade.avg_entry}` : ""}
              {Number(trade.realized_pnl) !== 0 ? ` · ${fmtSignedMoney(trade.realized_pnl)} realized` : ""}
            </p>
          </div>
          <div className="live-worst">
            <span>Worst case from here</span>
            <strong className={`live-mono ${worstNum >= 0 ? "live-up" : "live-down"}`}>{fmtSignedMoney(trade.worst_case)}</strong>
            <p>{trade.worst_case_note}</p>
          </div>
        </div>

        <StopRail
          trade={trade}
          onTighten={(stop) => tighten.mutate(stop)}
          onOpenWiden={(prefill) => setWiden(true, prefill)}
        />

        <div className="live-actions">
          {trade.can_tighten && <RiskReducingButton disabled={tighten.isPending} label="Tighten stop" onAction={() => tighten.mutate(undefined)} />}
          {trade.can_stop_to_entry && <RiskReducingButton disabled={lockStop.isPending} label="Stop to entry" onAction={() => lockStop.mutate()} />}
          {!isOption && trade.can_modify_stop && (
            <Button disabled={!trade.can_widen} onClick={() => setWiden(!widenOpen)}>Widen stop… <kbd>W</kbd></Button>
          )}
          {trade.can_cancel_armed && (
            <RiskReducingButton disabled={cancelArmed.isPending} label="Cancel armed order" onAction={() => cancelArmed.mutate()} />
          )}
          <span className="live-spacer" />
          {trade.can_exit && (
            <RiskReducingButton disabled={exitTrade.isPending} label="Exit now" onAction={() => exitTrade.mutate()} />
          )}
        </div>
        {!trade.can_modify_stop && trade.stop_modify_reason && <p>{trade.stop_modify_reason}</p>}
        {widenOpen && trade.can_modify_stop && (
          <WidenInline trade={trade} initialStop={widenPrefill} close={() => setWiden(false)} />
        )}
        {tighten.error && <p role="alert">{liveError(tighten.error)}</p>}
        {lockStop.error && <p role="alert">{liveError(lockStop.error)}</p>}
        {exitTrade.error && <p role="alert">{liveError(exitTrade.error)}</p>}
        {cancelRemainder.error && <p role="alert">{liveError(cancelRemainder.error)}</p>}
        {cancelArmed.error && <p role="alert">{liveError(cancelArmed.error)}</p>}

        <TargetFork trade={trade} />
      </div>

      <section aria-label="Trade timeline">
        <h3>What happened</h3>
        {trade.events.length === 0 ? <p>No recorded events yet.</p> : (
          <ul className="live-timeline">
            {trade.events.map((ev, index) => (
              <li key={ev.event_id ?? `${ev.kind}-${index}`}>
                <time className="live-mono">{ev.time ? ev.time.slice(11, 16) : "—"}</time>
                <span>{ev.summary}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  </article>;
}

export default function Live() {
  const client = useQueryClient();
  const [awayOpen, setAwayOpen] = useState(false);
  const [dismissedUnmatchedSig, setDismissedUnmatchedSig] = useState("");
  const [widenState, setWidenState] = useState<{ planId: string; prefill?: string } | null>(null);

  const live = useQuery({
    queryKey: LIVE_KEY,
    queryFn: liveApi.snapshot,
    retry: false,
    refetchInterval: 5000,
    refetchIntervalInBackground: false,
  });

  const snapshot = live.data;
  const primaryTrade = snapshot?.orbit_trades.find((t) => t.status !== "closed") ?? snapshot?.orbit_trades[0];

  const flattenOrbit = useMutation({
    mutationFn: liveApi.flattenOrbit,
    onSuccess: async (res) => {
      toast.info(
        `Flattened Orbit trades (${res.exited_trades.length} exited, ${res.canceled_armed.length} armed canceled). ${res.untouched_holdings_count} other holding(s) untouched.`,
      );
      await client.invalidateQueries({ queryKey: LIVE_KEY });
    },
  });

  const quickTighten = useMutation({
    mutationFn: (planId: string) => liveApi.tighten(planId),
    onSuccess: async (res) => { toast.success(`Stop tightened to $${res.new_stop}.`); await client.invalidateQueries({ queryKey: LIVE_KEY }); },
  });
  const quickLock = useMutation({
    mutationFn: (planId: string) => liveApi.stopToEntry(planId),
    onSuccess: async (res) => { toast.success(`Stop moved to entry ($${res.new_stop}).`); await client.invalidateQueries({ queryKey: LIVE_KEY }); },
  });
  const quickExit = useMutation({
    mutationFn: (planId: string) => liveApi.exitTrade(planId),
    onSuccess: async (res) => { toast.info(`Exited ${res.quantity} at market.`); await client.invalidateQueries({ queryKey: LIVE_KEY }); },
  });
  const quickCancelRest = useMutation({
    mutationFn: (planId: string) => liveApi.cancelRemainder(planId),
    onSuccess: async () => { toast.info("Canceled unfilled shares."); await client.invalidateQueries({ queryKey: LIVE_KEY }); },
  });

  // Shift+E (exit primary Orbit trade) and Shift+F (Orbit-only Flatten all).
  const onChord = useCallback((action: string) => {
    if (!snapshot?.connected) return;
    if (action === "Exit" && primaryTrade?.can_exit) quickExit.mutate(primaryTrade.plan_id);
    if (action === "Flatten Orbit trades") flattenOrbit.mutate();
  }, [snapshot?.connected, primaryTrade, quickExit, flattenOrbit]);
  useTradeShortcuts(onChord);

  // Single-key trade shortcuts: T (tighten), L (stop to entry), W (inline widen), C (cancel remainder).
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (!event.isTrusted || event.repeat || event.isComposing || isTyping(event)
          || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
      if (!primaryTrade) return;
      const key = event.key.toLowerCase();
      if (key === "t" && primaryTrade.can_tighten) { event.preventDefault(); quickTighten.mutate(primaryTrade.plan_id); }
      else if (key === "l" && primaryTrade.can_stop_to_entry) { event.preventDefault(); quickLock.mutate(primaryTrade.plan_id); }
      else if (key === "w" && primaryTrade.can_modify_stop && primaryTrade.can_widen) {
        event.preventDefault();
        setWidenState((cur) => cur?.planId === primaryTrade.plan_id ? null : { planId: primaryTrade.plan_id });
      } else if (key === "c" && primaryTrade.partial_fill?.can_cancel_remainder) {
        event.preventDefault();
        quickCancelRest.mutate(primaryTrade.plan_id);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [primaryTrade, quickTighten, quickLock, quickCancelRest]);

  const unmatchedSig = snapshot?.catch_up.has_unmatched
    ? `${snapshot.catch_up.unmatched_execution_count}:${snapshot.catch_up.unmatched_position_changes.map((c) => `${c.conid}:${c.broker_quantity}`).join(",")}`
    : "";
  const showCatchUp = awayOpen || (Boolean(unmatchedSig) && unmatchedSig !== dismissedUnmatchedSig);

  return <div className="workspace-content live-workspace">
    <p id="hold-help" className="sr-only">Hold the mouse button, Space, or Enter for 400 milliseconds to confirm a risk-adding action. Releasing, losing focus, or changing the stop cancels the hold.</p>
    <header className="live-header screen-heading">
      <div>
        <h1>Manage with a plan.</h1>
        <p>One-click protection (<kbd>T</kbd> tighten · <kbd>L</kbd> stop to entry · <kbd>⇧E</kbd> exit · <kbd>⇧F</kbd> flatten Orbit trades). Risk-adding actions require a 0.4 s hold.</p>
      </div>
      <div className="live-header-actions" data-agent-hidden="">
        <Button onClick={() => setAwayOpen((open) => !open)}>While you were away</Button>
        <Button disabled={live.isFetching} onClick={() => void live.refetch()}>Refresh</Button>
        <RiskReducingButton
          disabled={!snapshot?.connected || flattenOrbit.isPending}
          label="Flatten Orbit trades"
          onAction={() => { if (snapshot?.connected) flattenOrbit.mutate(); }}
        />
      </div>
    </header>

    {live.error && <p role="alert">{liveError(live.error)}</p>}
    {flattenOrbit.error && <p role="alert">{liveError(flattenOrbit.error)}</p>}

    {snapshot && !snapshot.connected && (
      <section role="alert" className="live-disconnect-banner" aria-label="Gateway disconnected">
        <strong>Gateway disconnected</strong>
        <p>{snapshot.disconnected_message}</p>
      </section>
    )}

    {snapshot && showCatchUp && (
      <CatchUpCard
        catchUp={snapshot.catch_up}
        close={() => {
          setAwayOpen(false);
          if (unmatchedSig) setDismissedUnmatchedSig(unmatchedSig);
        }}
      />
    )}

    {live.isPending && <p>Loading live trades and holdings…</p>}

    {snapshot && (
      <>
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
        <HoldingsPanel snapshot={snapshot} />
      </>
    )}
  </div>;
}
