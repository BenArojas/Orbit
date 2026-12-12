import { useState, type ReactElement, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import type { OptionLeg, OptionPosition, OptionQuote } from "@/types/liveOptions";
import { RiskReducingButton } from "../../safety";
import { fmtMoney, fmtSignedMoney, liveError, type LiveOrbitTrade } from "../api";
import { LIVE_KEY } from "../liveKeys";
import { useExitMutations } from "../useExitMutations";
import { isWorkingOptionExit, useOptionManagement } from "../useOptionManagement";
import { OptionExitTicket } from "./OptionExitTicket";

const number = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
const price = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const greekLabels: Record<string, string> = { delta: "Delta", gamma: "Gamma", theta: "Theta", vega: "Vega", impliedVol: "Implied volatility" };

function rightLabel(right: string | null) {
  return right === "C" ? "Call" : right === "P" ? "Put" : "Option";
}

function strikeLabel(leg: OptionLeg) {
  return leg.strike == null ? rightLabel(leg.right) : `${number.format(Number(leg.strike))} ${rightLabel(leg.right).toLowerCase()}`;
}

function expiryLabel(expiry: string) {
  const iso = /^\d{8}$/.test(expiry) ? `${expiry.slice(0, 4)}-${expiry.slice(4, 6)}-${expiry.slice(6)}T12:00:00Z` : expiry;
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? expiry : new Intl.DateTimeFormat("en-US", {
    month: "short", day: "numeric", year: "numeric", timeZone: "UTC",
  }).format(date);
}

function expiryText(expiry: string, remaining: number | null) {
  if (remaining === 0) return "Expires today";
  if (remaining != null && remaining < 0) return `Expired ${expiryLabel(expiry)}`;
  const date = `Expires ${expiryLabel(expiry)}`;
  return remaining == null ? date : `${date} · ${remaining} DTE`;
}

function OptionMoney({ value, signed = false }: { value: string | null; signed?: boolean }) {
  if (value == null) return <span aria-label="Unavailable">—</span>;
  return signed ? fmtSignedMoney(value) : fmtMoney(value);
}

function ageLabel(age: number | null) {
  if (age == null || age < 0) return null;
  if (age < 60) return `${Math.floor(age)}s ago`;
  if (age < 3600) return `${Math.floor(age / 60)} min old`;
  return `${Math.floor(age / 3600)} hr old`;
}

function quoteSource(quote: OptionQuote) {
  if (quote.source === "live") return "Live";
  if (quote.source === "delayed") return "Delayed";
  if (quote.source === "delayed_frozen") return "Delayed frozen";
  if (quote.source === "frozen") return "Frozen";
  return "Unavailable";
}

function positionBadge(position: OptionPosition) {
  if (position.state === "check_positions") return ["Check positions", "warning"];
  if (position.state === "disconnected_at_broker") return ["Broker unavailable", "warning"];
  if (position.state === "armed") return ["Armed", "neutral"];
  if (position.state === "closed") return ["Closed", "neutral"];
  const ages = position.legs.flatMap(({ quote }) => quote.age_seconds == null ? [] : [quote.age_seconds]);
  const age = ages.length ? ageLabel(Math.max(...ages)) : null;
  const label = position.mark == null ? "Option quote" : position.quote_source === "delayed" ? "Delayed" : "Live";
  return [age ? `${label} · ${age}` : label, label === "Live" ? "live" : "warning"];
}

function OptionHeader({ position }: { position: OptionPosition }) {
  const spread = position.kind === "option_spread";
  const [badge, tone] = positionBadge(position);
  const kind = position.legs[0]?.right ? rightLabel(position.legs[0].right) : "Option";
  const units = Number(position.quantity);
  return <header className="live-option-header">
    <div>
      <h2>{position.symbol}</h2>
      <span className="live-opt-badge">{spread ? `${kind} spread` : kind}</span>
      {units > 0 && <strong>{number.format(units)} {spread
        ? (units === 1 ? "spread" : "spreads")
        : `× ${strikeLabel(position.legs[0])}`}</strong>}
      {position.expiry && <span className="live-option-expiry">{expiryText(position.expiry, position.days_to_expiry)}</span>}
    </div>
    <span className="live-option-badge" data-tone={tone}>{badge}</span>
  </header>;
}

function Metric({ label, children, tone }: { label: string; children: ReactNode; tone?: string }) {
  return <div><dt>{label}</dt><dd className={`live-mono${tone ? ` ${tone}` : ""}`}>{children}</dd></div>;
}

function OptionMetrics({ position }: { position: OptionPosition }) {
  const spread = position.kind === "option_spread";
  const underlying = position.underlying?.quote.price;
  const checking = position.state === "check_positions";
  const pnl = position.state === "closed" ? position.realized_pnl : position.open_pnl;
  const tone = pnl != null && Number(pnl) !== 0
    ? Number(pnl) > 0 ? "live-up" : "live-down"
    : undefined;
  if (position.state === "closed") return <dl className="live-option-metrics">
    <Metric label="Realized P&L" tone={tone}><OptionMoney value={pnl} signed /></Metric>
  </dl>;
  return <dl className="live-option-metrics">
    {position.underlying && <Metric label={`${position.underlying.symbol} · Underlying`}>
      {underlying == null ? <span aria-label="Unavailable">—</span>
        : position.underlying.asset_type === "stock" ? fmtMoney(underlying) : price.format(Number(underlying))}
      {underlying != null && position.underlying.quote.source === "delayed" && <small>Delayed</small>}
    </Metric>}
    {position.state === "armed" ? <Metric label="Pending entry">
      {fmtMoney(position.entry_limit)} limit
    </Metric> : checking ? <>
      <Metric label={spread ? "Open spreads" : "Open contracts"}>Unverified</Metric>
      <Metric label="Estimated mark"><OptionMoney value={null} /></Metric>
    </> : <>
      <Metric label={spread ? "Debit → est. mark" : "Premium → mark"}>
        <OptionMoney value={position.entry_debit} /> <span className="live-option-arrow">→</span> <OptionMoney value={position.mark} />
      </Metric>
      <Metric label="Entry cost"><OptionMoney value={position.entry_cost} /></Metric>
    </>}
    {position.state !== "armed" && <Metric label={spread ? "Est. open P&L" : "Open P&L"} tone={tone}><OptionMoney value={pnl} signed /></Metric>}
  </dl>;
}

function SavedLevels({ position }: { position: OptionPosition }) {
  const levels = position.levels;
  if (!levels) return null;
  const current = position.underlying?.quote.price;
  const saved = [
    { label: "Target", value: levels.target_price },
    { label: "Trigger", value: levels.trigger_price },
    ...(levels.stop_price == null ? [] : [{ label: "Invalidation", value: levels.stop_price }]),
  ].sort((a, b) => Number(a.value) - Number(b.value));
  const low = Number(saved[0].value);
  const high = Number(saved[saved.length - 1].value);
  const offset = (value: string) => high === low ? 50 : Math.min(100, Math.max(0, (Number(value) - low) * 100 / (high - low)));
  const distance = current == null ? null : Number(current) - Number(levels.trigger_price);
  const status = distance == null ? "Saved levels" : distance === 0 ? "At trigger"
    : `${number.format(Math.abs(distance))} pts ${distance < 0 ? "below" : "above"} trigger`;
  return <div className="live-option-levels">
    <div><strong>{status}</strong><span>Levels only · No automatic stop</span></div>
    <div className="live-option-level-rail" aria-hidden="true">
      {current != null && <div style={{ width: `${offset(current)}%` }} />}
      {saved.map(({ label, value }) => <i key={label} data-level={label} style={{ left: `${offset(value)}%` }} />)}
      {current != null && <i data-level="Current" style={{ left: `${offset(current)}%` }} />}
    </div>
    <ul>{saved.map(({ label, value }) => <li key={label}>{label} <b>{number.format(Number(value))}</b></li>)}</ul>
  </div>;
}

function OptionLegs({ position }: { position: OptionPosition }) {
  const checking = position.state === "check_positions";
  return <ul className="live-option-legs" aria-label="Spread legs">
    {position.legs.map((leg) => {
      const qty = leg.quantity == null ? 0 : Number(leg.quantity);
      const signed = qty > 0 ? `+${qty}` : qty < 0 ? `−${Math.abs(qty)}` : checking ? "?" : "0";
      const value = checking ? qty === 0 ? "Missing" : "Reported" : <OptionMoney value={leg.quote.price} />;
      return <li key={leg.conid}>
        <span className="live-option-leg-qty" data-side={leg.side} aria-label={leg.side}>{signed}</span>
        <span>{strikeLabel(leg)}</span>
        <strong>{value}</strong>
      </li>;
    })}
  </ul>;
}

function QuoteDetails({ quote }: { quote: OptionQuote }) {
  const time = quote.received_at == null ? null : new Date(quote.received_at);
  const age = ageLabel(quote.age_seconds);
  return <div>
    <span>{quoteSource(quote)}{age && ` · ${age}`}</span>
    {time && <> · Received <time dateTime={quote.received_at ?? undefined}>{time.toLocaleTimeString()}</time></>}
    {quote.method && <span> · {quote.method === "last" ? "Last trade" : "Bid / ask midpoint"}</span>}
  </div>;
}

function OptionDetails({ position }: { position: OptionPosition }) {
  return <details className="live-option-details">
    <summary>Details</summary>
    <div>
      <p>{position.kind === "option_spread" ? "Net mark uses the long midpoint minus the short midpoint." : "Mark uses the bid / ask midpoint."}
        {" "}P&L is before fees.</p>
      <p>Recorded fees {fmtMoney(position.fees)}{position.multiplier ? ` · ${position.multiplier}× multiplier` : ""}</p>
      {position.underlying && <div><strong>{position.underlying.symbol} underlying</strong><QuoteDetails quote={position.underlying.quote} /></div>}
      {position.legs.map((leg) => <div key={leg.conid}>
        <strong>{leg.side === "long" ? "Long" : "Short"} {strikeLabel(leg)} · {leg.conid}</strong>
        <QuoteDetails quote={leg.quote} />
        {leg.quote.greeks && <dl>{Object.entries(leg.quote.greeks).flatMap(([key, val]) =>
          val == null ? [] : [<div key={key}><dt>{greekLabels[key] ?? key}</dt><dd>{val.toFixed(3)}</dd></div>])}</dl>}
      </div>)}
    </div>
  </details>;
}

function OptionFooter({ trade, position }: { trade: LiveOrbitTrade; position: OptionPosition }) {
  const query = useQueryClient();
  const { exitTrade, cancelArmed, cancelRemainder } = useExitMutations(trade);
  const management = useOptionManagement(trade.plan_id);
  const [ticketOpen, setTicketOpen] = useState(false);
  const checking = position.state === "check_positions";
  const spread = position.kind === "option_spread";
  const pending = management.available && isWorkingOptionExit(management.status.data?.active?.status);
  const singleExit = !spread && !checking && !trade.exit_block_reason && trade.can_exit;
  const manage = management.available && position.state === "open" && !trade.partial_fill?.can_cancel_remainder && (spread || singleExit);
  const reason = position.state === "closed" ? null : position.attention_reason ?? (manage ? null : trade.exit_block_reason);
  return <>
    <div className="live-option-footer">
      <span>{checking ? "Check positions at IBKR." : reason}</span>
      <div className="live-option-actions">
        <OptionDetails position={position} />
        {checking && <Button onClick={() => void query.invalidateQueries({ queryKey: LIVE_KEY })}>Refresh positions</Button>}
        {management.available && !pending && !ticketOpen && (manage || management.status.data?.active) &&
          <Button type="button" onClick={() => setTicketOpen(true)}>{manage ? "Manage paper exit" : "View paper exit"}</Button>}
        {!pending && singleExit && (
          <RiskReducingButton disabled={exitTrade.isPending} label="Exit now" onAction={() => exitTrade.mutate()} />
        )}
        {!pending && !checking && trade.can_cancel_armed && (
          <RiskReducingButton disabled={cancelArmed.isPending} label="Cancel armed order" onAction={() => cancelArmed.mutate()} />
        )}
        {!pending && !spread && !checking && trade.partial_fill?.can_cancel_remainder && (
          <RiskReducingButton disabled={cancelRemainder.isPending} label="Cancel the rest" onAction={() => cancelRemainder.mutate()} />
        )}
      </div>
    </div>
    {management.available && (pending || ticketOpen) && <OptionExitTicket
      planId={trade.plan_id} position={position} management={management} onClose={() => setTicketOpen(false)} />}
    {[exitTrade.error, cancelArmed.error, cancelRemainder.error].map((error, index) =>
      error && <p key={index} role="alert">{liveError(error)}</p>)}
  </>;
}

export function OptionPositionCard({ trade }: { trade: LiveOrbitTrade }): ReactElement {
  const position = trade.option_position;
  if (!position) return <></>;
  const checking = position.state === "check_positions";
  const spread = position.kind === "option_spread";
  return <article className="foundation-card live-option-card" aria-label={`Live option position ${position.symbol}`} data-agent-hidden="">
    <OptionHeader position={position} />
    <OptionMetrics position={position} />
    {position.state !== "closed" && (spread || position.levels || checking) && <div className="live-option-context">
      {spread && <OptionLegs position={position} />}
      {checking ? <p className="live-option-attention" role="status">{position.attention_reason}</p> : <SavedLevels position={position} />}
    </div>}
    <OptionFooter trade={trade} position={position} />
  </article>;
}
