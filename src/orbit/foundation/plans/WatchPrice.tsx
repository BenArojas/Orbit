import { useLayoutEffect, useState } from "react";
import { Button } from "@ui-sdk/react/button";
import { markSubmitAuthorized, markWatchPaint } from "@/lib/latencyMarks";
import { RiskAddingButton } from "../safety";
import { plansApi, type Plan, type Preview } from "./api";
import { useWatchAlerts } from "./useWatchAlerts";
import { useWatchPrice } from "./useWatchPrice";

const names = { unavailable: "Price unavailable", past_limit: "Past your entry limit. Do not chase.",
  at_entry: "At your entry reference", near: "Near your entry reference", waiting: "Waiting for your entry reference" };

export function WatchPrice({
  plan,
  preview,
  holdRevision,
  onArm,
  armPending,
}: {
  plan: Plan;
  preview?: Preview;
  holdRevision?: string;
  onArm?: () => void;
  armPending?: boolean;
}) {
  const { snapshot, timing, state, refresh } = useWatchPrice(plan);
  const [audioAlert, setAudioAlert] = useState(false);
  const [desktopAlert, setDesktopAlert] = useState(false);
  const available = snapshot != null && snapshot.status !== "unavailable";
  useWatchAlerts({
    symbol: `Contract ${plan.draft.conid}`,
    status: snapshot?.status,
    audioEnabled: audioAlert,
    desktopEnabled: desktopAlert,
  });

  useLayoutEffect(() => {
    if (!timing || document.hidden) return;
    let second = 0;
    const first = requestAnimationFrame(() => {
      second = requestAnimationFrame(() => markWatchPaint(timing.sequence, timing.callback_ms, available));
    });
    return () => { cancelAnimationFrame(first); cancelAnimationFrame(second); };
  }, [timing, available]);

  const toggleDesktop = async (checked: boolean) => {
    if (checked && typeof Notification !== "undefined" && Notification.permission === "default") {
      await Notification.requestPermission().catch(() => undefined);
    }
    setDesktopAlert(checked);
  };

  return <section className="plan-console" aria-label="Watch price">
    <h3>Watch price, never an order</h3>
    <div aria-live="polite">
      {snapshot ? <>
        <p>{names[snapshot.status]}{snapshot.distance != null && ` · distance $${snapshot.distance} (reference minus ask)`}</p>
        <p>Last check: {snapshot.checked_at} · {snapshot.market_data_type === "delayed" ? "Delayed" : snapshot.market_data_type} · {snapshot.quote.freshness} when checked</p>
        <p>Near means within ${snapshot.near_threshold} below ${snapshot.reference}, using your chase allowance. {snapshot.regular_hours ? "Regular session." : "Outside regular hours; entry is locked."}</p>
        {snapshot.option_live && <div className="option-live-reprice">
          <p>
            Underlying: {snapshot.option_live.underlying_price != null ? `$${snapshot.option_live.underlying_price.toFixed(2)}` : "n/a"} ·
            State: <strong>{snapshot.option_live.trigger_state}</strong> ·
            Re-priced limit: ${snapshot.option_live.suggested_limit} ({snapshot.option_live.contracts_for_budget} contracts, max loss ${snapshot.option_live.max_loss})
            {snapshot.option_live.estimated_payoff_at_target && ` · Est. target profit ~$${snapshot.option_live.estimated_payoff_at_target}`}
          </p>
          {snapshot.option_live.liquidity_warning && <p role="status">{snapshot.option_live.liquidity_warning}</p>}
          {snapshot.option_live.stop_alert && <p role="alert">Underlying crossed your stop alert level.</p>}
        </div>}
      </> : <p>{state === "unavailable" ? "Price unavailable. Waiting for the Gateway stream." : "Connecting to the watch price stream…"}</p>}
    </div>
    <div className="watch-alert-controls">
      <label><input type="checkbox" checked={audioAlert} onChange={(e) => setAudioAlert(e.target.checked)} /> Audio alert at entry</label>
      <label><input type="checkbox" checked={desktopAlert} onChange={(e) => { void toggleDesktop(e.target.checked); }} /> Desktop alert</label>
    </div>
    <p>{state === "snapshot" ? "Manual snapshot." : "Streams while this screen is visible."} Display only, never a trigger or permission to place.</p>
    <div className="plan-actions" data-agent-hidden="">
      <Button onClick={refresh}>Refresh watch price</Button>
      {preview?.eligible && onArm && holdRevision && !armPending && (
        <RiskAddingButton
          label="Arm from watch"
          revision={holdRevision}
          onHoldStart={() => { void plansApi.prewarm(plan).catch(() => undefined); }}
          onAction={() => { markSubmitAuthorized(plan.id); onArm(); }}
        />
      )}
    </div>
  </section>;
}
