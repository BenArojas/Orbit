import { Fragment, type Dispatch, type SetStateAction } from "react";
import { Button } from "@ui-sdk/react/button";
import { RiskReducingButton } from "../safety";
import { fmtMoney, fmtSignedMoney, type LiveHolding } from "./api";
import { pctLabel } from "./holdingsDisplay";

export interface HoldingActionProps {
  connected: boolean;
  protectingConid: number | null;
  protectStop: string;
  setProtectingConid: Dispatch<SetStateAction<number | null>>;
  setProtectStop: Dispatch<SetStateAction<string>>;
  closeHolding: { isPending: boolean; mutate: (conid: number) => void };
  protectHolding: { isPending: boolean; mutate: (args: { conid: number; stop: string }) => void };
}

function ProtectStopRow({ h, protectStop, setProtectStop, onCancel, protectHolding }: {
  h: LiveHolding;
  protectStop: string;
  setProtectStop: Dispatch<SetStateAction<string>>;
  onCancel: () => void;
  protectHolding: { isPending: boolean; mutate: (args: { conid: number; stop: string }) => void };
}) {
  return <tr className="holding-protect-row" data-agent-hidden="">
    <td colSpan={10}>
      <div className="holding-protect-bar">
        <div className="holding-protect-meta">
          <strong>Protect {h.symbol}</strong>
          <span>{h.quantity} shares · current {fmtMoney(h.market_price)} · GTC stop order</span>
        </div>
        <div className="live-protect-form">
          <input
            aria-label={`Protective stop for ${h.symbol}`}
            inputMode="decimal"
            placeholder="Stop $"
            value={protectStop}
            onChange={(e) => setProtectStop(e.target.value)}
          />
          <Button
            className="holding-protect-submit"
            disabled={!protectStop || protectHolding.isPending}
            onClick={() => protectHolding.mutate({ conid: h.conid, stop: protectStop })}
          >
            Place GTC stop
          </Button>
          <Button onClick={onCancel}>Cancel</Button>
        </div>
      </div>
    </td>
  </tr>;
}

function HoldingActionsCell({ h, connected, protectingConid, setProtectingConid, setProtectStop, closeHolding }: {
  h: LiveHolding;
} & HoldingActionProps) {
  const open = protectingConid === h.conid;
  return <td data-agent-hidden="">
    <div className="live-actions holding-cell-actions">
      {h.protection_status === "no_stop" && !h.is_option && (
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
      <RiskReducingButton
        disabled={!connected || closeHolding.isPending}
        label={`Close ${h.symbol}`}
        onAction={() => { if (connected) closeHolding.mutate(h.conid); }}
      />
    </div>
  </td>;
}

function HoldingRow({ h, ...actions }: { h: LiveHolding } & HoldingActionProps) {
  const gainPos = Number(h.unrealized_pnl ?? "0") >= 0;
  const dayPos = Number(h.daily_pnl ?? "0") >= 0;
  const open = actions.protectingConid === h.conid;
  return <Fragment>
    <tr className={open ? "holding-row-expanded" : undefined}>
      <td>
        <strong>{h.label}</strong>{" "}
        {h.is_option && <span className="live-opt-badge">Option</span>}
        <div>
          {h.is_option
            ? `Expires ${h.expiry ?? "unknown"}${h.dte != null ? ` · ${h.dte} days left` : ""} · ${h.multiplier}x`
            : h.sec_type}
        </div>
      </td>
      <td className="num live-mono">{h.quantity}</td>
      <td className="num live-mono">${h.avg_cost}</td>
      <td className="num live-mono">{fmtMoney(h.market_price)}</td>
      <td className="num live-mono">{fmtMoney(h.market_value)}</td>
      <td className={`num live-mono ${gainPos ? "live-up" : "live-down"}`}>
        {fmtSignedMoney(h.unrealized_pnl)}
        <div>{pctLabel(h.unrealized_pct)}</div>
      </td>
      <td className={`num live-mono ${dayPos ? "live-up" : "live-down"}`}>{fmtSignedMoney(h.daily_pnl)}</td>
      <td className="num live-mono">
        {h.vs_spy_3m != null ? `${h.vs_spy_3m >= 0 ? "+" : ""}${h.vs_spy_3m.toFixed(1)} pts` : "Unavailable"}
      </td>
      <td>
        {h.protection_status === "protected" && <span>Stop at ${h.stop_price}</span>}
        {h.protection_status === "option_defined_risk" && <span>At risk: {fmtMoney(h.at_risk_value)}</span>}
        {h.protection_status === "no_stop" && <span className="live-warn-badge">No stop</span>}
      </td>
      <HoldingActionsCell h={h} {...actions} />
    </tr>
    {open && (
      <ProtectStopRow
        h={h}
        protectStop={actions.protectStop}
        setProtectStop={actions.setProtectStop}
        onCancel={() => actions.setProtectingConid(null)}
        protectHolding={actions.protectHolding}
      />
    )}
  </Fragment>;
}

export function HoldingsTable({ holdings, ...actions }: { holdings: LiveHolding[] } & HoldingActionProps) {
  if (holdings.length === 0) return <p>No other holdings reported.</p>;
  return <div className="live-table-wrap">
    <table className="live-table">
      <thead>
        <tr>
          <th>Holding</th>
          <th className="num">Qty</th>
          <th className="num">Avg</th>
          <th className="num">Price</th>
          <th className="num">Value</th>
          <th className="num">Gain</th>
          <th className="num">Today</th>
          <th className="num">vs S&amp;P · 3M</th>
          <th>Protection</th>
          <th>Actions</th>
        </tr>
      </thead>
      <tbody>
        {holdings.map((h) => <HoldingRow key={h.conid} h={h} {...actions} />)}
      </tbody>
    </table>
  </div>;
}
