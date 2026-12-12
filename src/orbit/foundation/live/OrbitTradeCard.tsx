import { useState } from "react";
import { Button } from "@ui-sdk/react/button";
import { CatalystBadge } from "../components/CatalystBadge";
import { RiskReducingButton } from "../safety";
import { fmtMoney, fmtSignedMoney, liveError, type LiveEvent, type LiveOrbitTrade } from "./api";
import { StopRail } from "./StopRail";
import { WidenInline } from "./WidenInline";
import { TargetFork } from "./TargetFork";
import { PyramidAddControl } from "../plans/PyramidAddControl";
import { PartialTrimControls } from "./PartialTrimControls";
import { StopPresetsBar } from "./StopPresetsBar";
import { useStopMutations } from "./useStopMutations";
import { useExitMutations } from "./useExitMutations";
import { OptionPositionCard } from "./components/OptionPositionCard";

function TradeCardHeader({ trade, isOption }: { trade: LiveOrbitTrade; isOption: boolean }) {
  const isSpread = trade.instrument === "option_spread";
  return <div className="live-header">
    <div>
      <div className="live-header-actions">
        <span className="foundation-badge">{trade.status}</span>
        <span className="foundation-badge">{trade.horizon === "intraday" ? "Intraday" : "Swing"}</span>
        {isOption && <span className="live-opt-badge">{isSpread ? "Option spread" : "Option"}</span>}
        {!isSpread && trade.time_exit && <span className="foundation-badge live-mono">Auto-exit {trade.time_exit}</span>}
        <CatalystBadge conid={trade.conid} symbol={trade.symbol} compact />
      </div>
      <h2 style={{ marginTop: 8, marginBottom: 4 }}>
        {trade.symbol}{isOption && !isSpread ? ` · ${trade.right ?? ""} ${trade.strike ?? ""} · exp ${trade.expiry ?? "—"}` : ""} · rev {trade.revision}
      </h2>
    </div>
  </div>;
}

function PartialFillNotice({ trade, pending, onCancelRemainder }: {
  trade: LiveOrbitTrade;
  pending: boolean;
  onCancelRemainder: () => void;
}) {
  const [keepWaitingNote, setKeepWaitingNote] = useState(false);
  if (!trade.partial_fill) return null;
  return <section className="foundation-card live-partial" aria-label="Partial fill">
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
        <RiskReducingButton disabled={pending} label="Cancel the rest" onAction={() => onCancelRemainder()} />
      )}
    </div>
  </section>;
}

function TradePnlSummary({ trade, isOption }: { trade: LiveOrbitTrade; isOption: boolean }) {
  const pnlNum = Number(trade.total_pnl ?? "0");
  const worstNum = Number(trade.worst_case ?? "0");
  return <div className="live-trade-top">
    <div>
      <span>{trade.status === "closed" ? "Result" : "Right now"}</span>
      <div className={`live-pnl-big live-mono ${pnlNum >= 0 ? "live-up" : "live-down"}`}>
        {fmtSignedMoney(trade.total_pnl)}
        {trade.r_multiple != null && (
          <span className="live-r-badge">
            {" "}({trade.r_multiple >= 0 ? "+" : ""}{trade.r_multiple.toFixed(2)}R)
          </span>
        )}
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
  </div>;
}

function TradeActionBar({ trade, isOption, widenOpen, setWiden, tighten, lockStop, cancelArmed, exitTrade }: {
  trade: LiveOrbitTrade;
  isOption: boolean;
  widenOpen: boolean;
  setWiden: (open: boolean, prefill?: string) => void;
  tighten: { isPending: boolean; mutate: (stop?: string) => void };
  lockStop: { isPending: boolean; mutate: () => void };
  cancelArmed: { isPending: boolean; mutate: () => void };
  exitTrade: { isPending: boolean; mutate: () => void };
}) {
  const isSpread = trade.instrument === "option_spread";
  const exitBlockReason = trade.exit_block_reason ?? (isSpread ? "Close both spread legs together at IBKR." : null);
  return <div className="live-actions">
    {!isSpread && trade.can_tighten && <RiskReducingButton disabled={tighten.isPending} label="Tighten stop" onAction={() => tighten.mutate(undefined)} />}
    {!isSpread && trade.can_stop_to_entry && <RiskReducingButton disabled={lockStop.isPending} label="Stop to entry" onAction={() => lockStop.mutate()} />}
    {!isOption && trade.can_modify_stop && (
      <Button disabled={!trade.can_widen} onClick={() => setWiden(!widenOpen)}>Widen stop… <kbd>W</kbd></Button>
    )}
    {trade.can_cancel_armed && (
      <RiskReducingButton disabled={cancelArmed.isPending} label="Cancel armed order" onAction={() => cancelArmed.mutate()} />
    )}
    <span className="live-spacer" />
    {exitBlockReason ? <p>{exitBlockReason}</p> : trade.can_exit && (
      <RiskReducingButton disabled={exitTrade.isPending} label="Exit now" onAction={() => exitTrade.mutate()} />
    )}
  </div>;
}

function TradeTimeline({ events }: { events: LiveEvent[] }) {
  return <section aria-label="Trade timeline">
    <h3>What happened</h3>
    {events.length === 0 ? <p>No recorded events yet.</p> : (
      <ul className="live-timeline">
        {events.map((ev, index) => (
          <li key={ev.event_id ?? `${ev.kind}-${index}`}>
            <time className="live-mono">{ev.time ? ev.time.slice(11, 16) : "—"}</time>
            <span>{ev.summary}</span>
          </li>
        ))}
      </ul>
    )}
  </section>;
}

interface OrbitTradeCardProps {
  trade: LiveOrbitTrade;
  widenOpen: boolean;
  widenPrefill?: string;
  setWiden: (open: boolean, prefill?: string) => void;
}

export function OrbitTradeCard(props: OrbitTradeCardProps) {
  return props.trade.option_position
    ? <OptionPositionCard trade={props.trade} />
    : <StandardTradeCard {...props} />;
}

function StandardTradeCard({ trade, widenOpen, widenPrefill, setWiden }: OrbitTradeCardProps) {
  const { tighten, lockStop } = useStopMutations(trade.plan_id);
  const { exitTrade, cancelRemainder, cancelArmed } = useExitMutations(trade);
  const isSpread = trade.instrument === "option_spread";
  const isOption = trade.instrument !== "stock";

  return <article className="foundation-card" aria-label={`Live trade ${trade.symbol}`} data-agent-hidden="">
    <TradeCardHeader trade={trade} isOption={isOption} />
    {!isSpread && trade.protection_warning && <p role="alert">{trade.protection_warning}</p>}
    {!isSpread && <PartialFillNotice trade={trade} pending={cancelRemainder.isPending} onCancelRemainder={() => cancelRemainder.mutate()} />}
    <div className="live-trade-grid">
      <div>
        <TradePnlSummary trade={trade} isOption={isOption} />
        {!isSpread && <StopRail trade={trade} onTighten={(stop) => tighten.mutate(stop)} onOpenWiden={(prefill) => setWiden(true, prefill)} />}
        {!isSpread && <StopPresetsBar trade={trade} onTighten={(stop) => tighten.mutate(stop)} tightenPending={tighten.isPending} />}
        <TradeActionBar trade={trade} isOption={isOption} widenOpen={widenOpen} setWiden={setWiden}
          tighten={tighten} lockStop={lockStop} cancelArmed={cancelArmed} exitTrade={exitTrade} />
        {!isSpread && <PartialTrimControls trade={trade} />}
        {!isSpread && <PyramidAddControl trade={trade} />}
        {!isSpread && !trade.can_modify_stop && trade.stop_modify_reason && <p>{trade.stop_modify_reason}</p>}
        {!isSpread && widenOpen && trade.can_modify_stop && (
          <WidenInline trade={trade} initialStop={widenPrefill} close={() => setWiden(false)} />
        )}
        {tighten.error && <p role="alert">{liveError(tighten.error)}</p>}
        {lockStop.error && <p role="alert">{liveError(lockStop.error)}</p>}
        {exitTrade.error && <p role="alert">{liveError(exitTrade.error)}</p>}
        {cancelRemainder.error && <p role="alert">{liveError(cancelRemainder.error)}</p>}
        {cancelArmed.error && <p role="alert">{liveError(cancelArmed.error)}</p>}

        {!isSpread && <TargetFork trade={trade} />}
      </div>

      <TradeTimeline events={trade.events} />
    </div>
  </article>;
}
