import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { toast } from "sonner";
import { RiskAddingButton } from "../safety";
import { blockNames } from "../plans/api";
import { fmtMoney, liveApi, liveError, type LiveOrbitTrade } from "./api";

const REASON_CHIPS = [
  "Support is just below",
  "Stop sits inside normal noise",
  "News is moving it",
] as const;

export function WidenInline({ trade, initialStop, close }: {
  trade: LiveOrbitTrade;
  initialStop?: string;
  close: () => void;
}) {
  const client = useQueryClient();
  const currentStop = Number(trade.current_stop ?? "0");
  const defaultNew = initialStop ?? Math.max(0.01, currentStop - 0.10).toFixed(2);
  const [newStop, setNewStop] = useState(defaultNew);
  const [settledStop, setSettledStop] = useState(defaultNew);
  const [reason, setReason] = useState("");

  useEffect(() => {
    const timer = setTimeout(() => setSettledStop(newStop), 180);
    return () => clearTimeout(timer);
  }, [newStop]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.isTrusted && event.key === "Escape") close();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [close]);

  const preview = useQuery({
    queryKey: ["widen-preview", trade.plan_id, trade.current_stop, settledStop],
    queryFn: () => liveApi.widenPreview(trade.plan_id, settledStop),
    enabled: !!settledStop && Number(settledStop) > 0 && Number(settledStop) < currentStop,
    retry: false,
  });

  const widen = useMutation({
    mutationFn: () => liveApi.widen(trade.plan_id, {
      new_stop: newStop,
      expected_stop: trade.current_stop ?? "",
      reason: reason.trim(),
    }),
    onSuccess: async (res) => {
      toast.warning(`Stop widened to $${res.new_stop}.`);
      await client.invalidateQueries({ queryKey: ["live-snapshot"] });
      close();
    },
  });

  const sliderMin = Math.max(0.01, Number((currentStop - 1.50).toFixed(2)));
  const sliderMax = Math.max(0.01, Number((currentStop - 0.01).toFixed(2)));
  const reasonReady = reason.trim().length >= 8;
  const canHold = newStop === settledStop && preview.isSuccess && preview.data.allowed && reasonReady && !widen.isPending;

  return <section className="live-widen" aria-label="Widen stop inline" data-agent-hidden="">
    <div className="live-catchup-head">
      <div>
        <h3>Widen your stop</h3>
        <p>You would risk more than planned. It must fit your per-trade limit and include a reason saved to your log.</p>
      </div>
      <Button onClick={close}>Cancel <kbd>Esc</kbd></Button>
    </div>
    <div className="live-widen-grid">
      <div>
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
      </div>
      <div className="plan-sizing">
        {preview.isPending && <span>Checking risk limit…</span>}
        {preview.error && <span role="alert">{liveError(preview.error)}</span>}
        {preview.data && <>
          <span>Planned stop loss moves from <strong className="live-mono">{fmtMoney(preview.data.current_risk)}</strong> to <strong className={`live-mono ${preview.data.allowed ? "" : "live-down"}`}>{fmtMoney(preview.data.new_risk)}</strong>.</span>
          <span>Per-trade limit: {fmtMoney(preview.data.max_risk)}.</span>
          {!preview.data.allowed && (
            <p role="alert">Blocked: {preview.data.blocks.map((b) => blockNames[b] ?? b).join(" ")}</p>
          )}
        </>}
      </div>
    </div>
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
    <div className="live-actions">
      {canHold ? (
        <RiskAddingButton
          label="Hold to widen stop"
          revision={`${trade.plan_id}:${trade.current_stop}:${newStop}:${reason.trim()}`}
          onAction={() => widen.mutate()}
        />
      ) : (
        <Button disabled>
          {!reasonReady ? "Enter a reason (8+ chars)" : preview.data && !preview.data.allowed ? "Blocked by risk limit" : "Hold to widen stop"}
        </Button>
      )}
    </div>
    {widen.error && <p role="alert">{liveError(widen.error)}</p>}
  </section>;
}
