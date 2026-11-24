import { useEffect, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { isTyping } from "../safety";
import { fmtSignedMoney, liveApi, liveError, type LiveOrbitTrade } from "./api";

export function TargetFork({ trade }: { trade: LiveOrbitTrade }) {
  const fork = trade.target1_fork;
  const client = useQueryClient();
  const totalSec = fork?.default_seconds ?? 45;
  const [secondsLeft, setSecondsLeft] = useState(totalSec);
  const firedRef = useRef(false);
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const stopTimer = () => {
    if (intervalRef.current) {
      clearInterval(intervalRef.current);
      intervalRef.current = null;
    }
  };

  const choose = useMutation({
    mutationFn: ({ choice, auto }: { choice: "keep" | "stop_to_entry" | "exit"; auto?: boolean }) =>
      liveApi.resolveFork(trade.plan_id, choice, Boolean(auto)),
    onSuccess: async (_res, vars) => {
      const label = vars.choice === "keep" ? "Kept plan" : vars.choice === "stop_to_entry" ? "Stop moved to entry" : "Exited remaining shares";
      toast.success(label);
      await client.invalidateQueries({ queryKey: ["live-snapshot"] });
    },
    onError: () => {
      firedRef.current = false;
    },
  });

  const submitChoice = (choice: "keep" | "stop_to_entry" | "exit", auto = false) => {
    if (firedRef.current) return;
    firedRef.current = true;
    stopTimer();
    choose.mutate({ choice, auto });
  };

  useEffect(() => {
    setSecondsLeft(totalSec);
    firedRef.current = false;
  }, [trade.plan_id, fork?.target_price, totalSec]);

  useEffect(() => {
    if (!fork?.active) return;
    intervalRef.current = setInterval(() => {
      setSecondsLeft((prev) => {
        if (prev <= 1) {
          submitChoice("keep", true);
          return 0;
        }
        return prev - 1;
      });
    }, 1000);
    return stopTimer;
  }, [fork?.active, trade.plan_id]);

  useEffect(() => {
    if (!fork?.active) return;
    const onKey = (event: KeyboardEvent) => {
      if (!event.isTrusted || event.repeat || event.isComposing || isTyping(event) || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
      if (event.key === "1") { event.preventDefault(); submitChoice("keep"); }
      else if (event.key === "2" && fork.can_move_stop_to_entry) { event.preventDefault(); submitChoice("stop_to_entry"); }
      else if (event.key === "3" && trade.can_exit) { event.preventDefault(); submitChoice("exit"); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [fork?.active, fork?.can_move_stop_to_entry, trade.can_exit]);

  if (!fork?.active) return null;

  return <section className="foundation-card" aria-label="Target 1 decision" data-agent-hidden="">
    <div className="live-catchup-head">
      <div>
        <h3>Target 1 hit at ${fork.target_price}</h3>
        <p>Sold {fork.sold_quantity} shares ({fmtSignedMoney(fork.realized_pnl)} locked in). Choose what happens to the remaining {fork.remaining_quantity} shares, or do nothing to keep the plan.</p>
      </div>
      <span className="foundation-badge live-mono">Keeps plan in {secondsLeft}s</span>
    </div>
    <div className="live-fork-grid">
      <button
        type="button"
        className="live-fork-btn live-fork-default"
        disabled={choose.isPending}
        onClick={(e) => { if (e.nativeEvent.isTrusted) submitChoice("keep"); }}
      >
        <span><kbd>1</kbd> Default</span>
        <strong>Keep plan</strong>
        <span>Hold {fork.remaining_quantity} for ${fork.next_target}. Stop stays at ${trade.current_stop ?? "—"}.</span>
        <span className="live-fork-bar" style={{ width: `${(secondsLeft / totalSec) * 100}%` }} />
      </button>
      <button
        type="button"
        className="live-fork-btn"
        disabled={choose.isPending || !fork.can_move_stop_to_entry}
        onClick={(e) => { if (e.nativeEvent.isTrusted) submitChoice("stop_to_entry"); }}
      >
        <span><kbd>2</kbd> Risk-reducing</span>
        <strong>Lock in profit</strong>
        <span>Move stop to entry (${trade.avg_entry ?? "—"}). Gaps or slippage can still lose.</span>
      </button>
      <button
        type="button"
        className="live-fork-btn"
        disabled={choose.isPending || !trade.can_exit}
        onClick={(e) => { if (e.nativeEvent.isTrusted) submitChoice("exit"); }}
      >
        <span><kbd>3</kbd> Risk-reducing</span>
        <strong>Exit now</strong>
        <span>Sell the remaining {fork.remaining_quantity} shares at market.</span>
      </button>
    </div>
    {choose.error && <p role="alert">{liveError(choose.error)}</p>}
  </section>;
}
