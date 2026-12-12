import { Fragment, type Dispatch, type SetStateAction } from "react";
import { Button } from "@ui-sdk/react/button";
import type { HoldingProtectionUpdate } from "@/types/workingOrderCancellation";
import { RiskReducingButton } from "../safety";
import { fmtMoney, type LiveHolding } from "./api";
import { HoldingProtectRow } from "./HoldingProtectRow";
import { HoldingSideBadge } from "./HoldingSideBadge";
import { holdingMoney, holdingNumber, holdingSide, pctLabel } from "./holdingsDisplay";

export interface HoldingActionProps {
  connected: boolean;
  protectingConid: number | null;
  protectStop: string;
  setProtectingConid: Dispatch<SetStateAction<number | null>>;
  setProtectStop: Dispatch<SetStateAction<string>>;
  closeHolding: { isPending: boolean; mutate: (conid: number) => void };
  protectHolding: { isPending: boolean; mutate: (args: { conid: number; stop: string }) => void };
  adoptHolding?: { isPending: boolean; mutate: (args: { conid: number; stop: string; target: string }) => void };
  protectionUpdates?: ReadonlyMap<number, HoldingProtectionUpdate>;
}

function HoldingActionsCell({ h, connected, protectingConid, setProtectingConid, setProtectStop, closeHolding, protectionUpdates }: {
  h: LiveHolding;
} & HoldingActionProps) {
  if (h.exit_block_reason) return <td data-agent-hidden="" className="holding-managed-at-broker">
    {h.exit_block_reason}
  </td>;
  if (!(h.quantity > 0)) return <td data-agent-hidden="" className="holding-managed-at-broker">
    {h.quantity < 0 ? "Manage at IBKR" : "Unavailable"}
  </td>;
  const open = protectingConid === h.conid;
  return <td data-agent-hidden="">
    <div className="live-actions holding-cell-actions">
      {h.protection_status === "no_stop" && !h.is_option && !protectionUpdates?.has(h.conid) && (
        <Button
          disabled={!connected}
          aria-expanded={open}
          onClick={() => {
            setProtectingConid(open ? null : h.conid);
            const fallback = h.market_price ? (Number(h.market_price) * 0.95).toFixed(2) : "";
            setProtectStop(fallback);
          }}
        >
          Protect it
        </Button>
      )}
      {h.can_exit !== false && <RiskReducingButton
        disabled={!connected || closeHolding.isPending}
        label={`Close ${h.symbol}`}
        onAction={() => { if (connected) closeHolding.mutate(h.conid); }}
      />}
    </div>
  </td>;
}

function HoldingProtectionCell({ holding, update }: {
  holding: LiveHolding;
  update?: HoldingProtectionUpdate;
}) {
  if (update) return <td>
    <span className="live-warn-badge">{update.phase === "pending" ? "Removal pending" : "Updating protection"}</span>
    {update.price != null && <small className="live-cell-detail">Stop in this request {fmtMoney(update.price.toFixed(2))}</small>}
  </td>;
  return <td>
    {holding.protection_status === "protected" && <span className="live-order-status">Stop at ${holding.stop_price}</span>}
    {holding.protection_status === "option_defined_risk" && <span>{holding.quantity < 0
      ? "Risk unavailable" : `At risk: ${fmtMoney(holding.at_risk_value)}`}</span>}
    {holding.protection_status === "no_stop" && <span className="live-warn-badge">No stop</span>}
  </td>;
}

function HoldingPnl({ value, pct }: { value: string | null; pct?: number | null }) {
  const amount = holdingNumber(value);
  const tone = amount == null || amount === 0 ? "" : amount > 0 ? " live-up" : " live-down";
  return <td className={`num live-mono${tone}`}>
    {holdingMoney(amount, true)}
    {pct !== undefined && <small className="live-cell-detail">{pctLabel(pct)}</small>}
  </td>;
}

function HoldingRow({ h, ...actions }: { h: LiveHolding } & HoldingActionProps) {
  const update = actions.protectionUpdates?.get(h.conid);
  const open = h.quantity > 0 && actions.connected && actions.protectingConid === h.conid && !update;
  return <Fragment>
    <tr className={open ? "holding-row-expanded" : undefined} data-cancellation-pending={Boolean(update) || undefined}>
      <th scope="row">
        <strong>{h.label}</strong>{" "}
        {h.is_option && <span className="live-opt-badge">Option</span>}
        <small className="live-cell-detail">
          {h.is_option
            ? `Expires ${h.expiry ?? "unknown"}${h.dte != null ? ` · ${h.dte} days left` : ""} · ${h.multiplier}x`
            : h.sec_type}
        </small>
      </th>
      <td><HoldingSideBadge side={holdingSide(h.quantity)} /></td>
      <td className="num live-mono">{h.quantity}</td>
      <td className="num live-mono">${h.avg_cost}</td>
      <td className="num live-mono">{fmtMoney(h.market_price)}</td>
      <td className="num live-mono">{holdingMoney(holdingNumber(h.market_value), true)}</td>
      <HoldingPnl value={h.unrealized_pnl} pct={h.unrealized_pct} />
      <HoldingPnl value={h.daily_pnl} />
      <td className="num live-mono">
        {h.vs_spy_3m != null ? `${h.vs_spy_3m >= 0 ? "+" : ""}${h.vs_spy_3m.toFixed(1)} pts` : "Unavailable"}
      </td>
      <HoldingProtectionCell holding={h} update={update} />
      <HoldingActionsCell h={h} {...actions} />
    </tr>
    {open && (
      <HoldingProtectRow
        h={h}
        protectStop={actions.protectStop}
        setProtectStop={actions.setProtectStop}
        onCancel={() => actions.setProtectingConid(null)}
        protectHolding={actions.protectHolding}
        adoptHolding={actions.adoptHolding}
      />
    )}
  </Fragment>;
}

export function HoldingsTable({ holdings, ...actions }: { holdings: LiveHolding[] } & HoldingActionProps) {
  if (holdings.length === 0) return <p>No IBKR positions opened outside Orbit.</p>;
  return <div className="live-table-wrap">
    <table className="live-table" aria-label="Positions opened outside Orbit">
      <thead>
        <tr>
          <th scope="col">Holding</th>
          <th scope="col">Side</th>
          <th scope="col" className="num">Qty</th>
          <th scope="col" className="num">Avg</th>
          <th scope="col" className="num">Price</th>
          <th scope="col" className="num">Value</th>
          <th scope="col" className="num">Gain</th>
          <th scope="col" className="num">Today</th>
          <th scope="col" className="num">vs S&amp;P · 3M</th>
          <th scope="col">Protection</th>
          <th scope="col">Actions</th>
        </tr>
      </thead>
      <tbody>
        {holdings.map((h) => <HoldingRow key={h.conid} h={h} {...actions} />)}
      </tbody>
    </table>
  </div>;
}
