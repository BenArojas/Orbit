import { useState } from "react";
import type { UseQueryResult } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { RiskAddingButton } from "../safety";
import { blockNames } from "../plans/api";
import { fmtMoney, liveError, type LiveOrbitTrade, type WidenPreview } from "./api";
import { useSettledStop } from "./useSettledStop";
import { useEscapeToClose } from "./useEscapeToClose";
import { useWidenStop } from "./useWidenStop";

const REASON_CHIPS = [
  "Support is just below",
  "Stop sits inside normal noise",
  "News is moving it",
] as const;

function WidenStopInputs({ newStop, setNewStop, sliderMin, sliderMax }: {
  newStop: string;
  setNewStop: (stop: string) => void;
  sliderMin: number;
  sliderMax: number;
}) {
  return <div>
    <label>
      New stop ($)
      <input aria-label="New stop price" inputMode="decimal" value={newStop} onChange={(e) => setNewStop(e.target.value)} />
    </label>
    <input
      aria-label="New stop slider"
      type="range"
      min={sliderMin}
      max={sliderMax}
      step="0.01"
      value={Number(newStop) || sliderMax}
      onChange={(e) => setNewStop(Number(e.target.value).toFixed(2))}
    />
  </div>;
}

function WidenRiskPreview({ preview }: { preview: UseQueryResult<WidenPreview, Error> }) {
  return <div className="plan-sizing">
    {preview.isPending && <span>Checking risk limit…</span>}
    {preview.error && <span role="alert">{liveError(preview.error)}</span>}
    {preview.data && <>
      <span>Planned stop loss moves from <strong className="live-mono">{fmtMoney(preview.data.current_risk)}</strong> to <strong className={`live-mono ${preview.data.allowed ? "" : "live-down"}`}>{fmtMoney(preview.data.new_risk)}</strong>.</span>
      <span>Per-trade limit: {fmtMoney(preview.data.max_risk)}.</span>
      {!preview.data.allowed && (
        <p role="alert">Blocked: {preview.data.blocks.map((b) => blockNames[b] ?? b).join(" ")}</p>
      )}
    </>}
  </div>;
}

function WidenReasonPicker({ reason, setReason }: { reason: string; setReason: (reason: string) => void }) {
  return <>
    <div className="live-chips" role="group" aria-label="Common widen reasons">
      {REASON_CHIPS.map((chip) => (
        <Button key={chip} aria-pressed={reason === chip} onClick={() => setReason(chip)}>{chip}</Button>
      ))}
    </div>
    <label>
      Why? (saved to your trade log, at least 8 characters)
      <input
        type="text"
        aria-label="Widen stop reason"
        placeholder="Or type your own reason"
        value={reason}
        onChange={(e) => setReason(e.target.value)}
      />
    </label>
  </>;
}

function WidenHoldAction({ trade, newStop, reason, preview, reasonReady, canHold, onWiden }: {
  trade: LiveOrbitTrade;
  newStop: string;
  reason: string;
  preview: UseQueryResult<WidenPreview, Error>;
  reasonReady: boolean;
  canHold: boolean;
  onWiden: () => void;
}) {
  return <div className="live-actions">
    {canHold ? (
      <RiskAddingButton
        label="Hold to widen stop"
        revision={`${trade.plan_id}:${trade.current_stop}:${newStop}:${reason.trim()}`}
        onAction={onWiden}
      />
    ) : (
      <Button disabled>
        {!reasonReady ? "Enter a reason (8+ chars)" : preview.data && !preview.data.allowed ? "Blocked by risk limit" : "Hold to widen stop"}
      </Button>
    )}
  </div>;
}

export function WidenInline({ trade, initialStop, close }: {
  trade: LiveOrbitTrade;
  initialStop?: string;
  close: () => void;
}) {
  const currentStop = Number(trade.current_stop ?? "0");
  const defaultNew = initialStop ?? Math.max(0.01, currentStop - 0.10).toFixed(2);
  const [newStop, setNewStop] = useState(defaultNew);
  const [reason, setReason] = useState("");
  const settledStop = useSettledStop(newStop);
  useEscapeToClose(close);
  const { preview, widen, reasonReady, canHold } = useWidenStop({ trade, newStop, settledStop, reason, close });

  const sliderMin = Math.max(0.01, Number((currentStop - 1.50).toFixed(2)));
  const sliderMax = Math.max(0.01, Number((currentStop - 0.01).toFixed(2)));

  return <section className="live-widen" aria-label="Widen stop inline" data-agent-hidden="">
    <div className="live-catchup-head">
      <div>
        <h3>Widen your stop</h3>
        <p>You would risk more than planned. It must fit your per-trade limit and include a reason saved to your log.</p>
      </div>
      <Button onClick={close}>Cancel <kbd>Esc</kbd></Button>
    </div>
    <div className="live-widen-grid">
      <WidenStopInputs newStop={newStop} setNewStop={setNewStop} sliderMin={sliderMin} sliderMax={sliderMax} />
      <WidenRiskPreview preview={preview} />
    </div>
    <WidenReasonPicker reason={reason} setReason={setReason} />
    <WidenHoldAction trade={trade} newStop={newStop} reason={reason} preview={preview} reasonReady={reasonReady} canHold={canHold} onWiden={() => widen.mutate()} />
    {widen.error && <p role="alert">{liveError(widen.error)}</p>}
  </section>;
}
