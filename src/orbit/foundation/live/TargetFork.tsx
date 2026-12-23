import type { ReactNode } from "react";
import { fmtSignedMoney, liveError, type LiveOrbitTrade } from "./api";
import { useTargetFork } from "./useTargetFork";

function ForkChoiceButton({ className, disabled, onChoose, children }: { className: string; disabled: boolean; onChoose: () => void; children: ReactNode }) {
  return <button type="button" className={className} disabled={disabled}
    onClick={(e) => { if (e.nativeEvent.isTrusted) onChoose(); }}>{children}</button>;
}

export function TargetFork({ trade }: { trade: LiveOrbitTrade }) {
  const { fork, totalSec, secondsLeft, choose, submitChoice } = useTargetFork(trade);

  if (!fork?.active) return null;

  return <section className="foundation-card" aria-label="Target 1 decision" data-agent-hidden="">
    <div className="live-catchup-head">
      <div>
        <h3>Target 1 hit at ${fork.target_price}</h3>
        <p>Sold {fork.sold_quantity} shares ({fmtSignedMoney(fork.realized_pnl)} locked in). Choose what happens to the remaining {fork.remaining_quantity} shares, or do nothing to keep the plan.</p>
      </div>
      <span className="foundation-badge live-mono">Keeps plan in {secondsLeft}s</span>
    </div>
    <ForkChoices trade={trade} fork={fork} choose={choose} submitChoice={submitChoice} secondsLeft={secondsLeft} totalSec={totalSec} />
    {choose.error && <p role="alert">{liveError(choose.error)}</p>}
  </section>;
}

function ForkDefaultChoice({ trade, fork, choose, submitChoice, secondsLeft, totalSec }: { trade: LiveOrbitTrade; fork: NonNullable<LiveOrbitTrade["target1_fork"]>; choose: ReturnType<typeof useTargetFork>["choose"]; submitChoice: ReturnType<typeof useTargetFork>["submitChoice"]; secondsLeft: number; totalSec: number }) {
  return <ForkChoiceButton
        className="live-fork-btn live-fork-default"
        disabled={choose.isPending}
        onChoose={() => submitChoice("keep")}
      >
        <span><kbd>1</kbd> Default</span>
        <strong>Keep plan</strong>
        <span>Hold {fork.remaining_quantity} for ${fork.next_target}. Stop stays at ${trade.current_stop ?? "—"}.</span>
        <span className="live-fork-bar" style={{ transform: `scaleX(${Math.max(0, Math.min(1, secondsLeft / totalSec))})` }} />
      </ForkChoiceButton>;
}

function ForkChoices({ trade, fork, choose, submitChoice, secondsLeft, totalSec }: { trade: LiveOrbitTrade; fork: NonNullable<LiveOrbitTrade["target1_fork"]>; choose: ReturnType<typeof useTargetFork>["choose"]; submitChoice: ReturnType<typeof useTargetFork>["submitChoice"]; secondsLeft: number; totalSec: number }) {
  return <div className="live-fork-grid">
      <ForkDefaultChoice trade={trade} fork={fork} choose={choose} submitChoice={submitChoice} secondsLeft={secondsLeft} totalSec={totalSec} />
      <ForkChoiceButton
        className="live-fork-btn"
        disabled={choose.isPending || !fork.can_move_stop_to_entry}
        onChoose={() => submitChoice("stop_to_entry")}
      >
        <span><kbd>2</kbd> Risk-reducing</span>
        <strong>Lock in profit</strong>
        <span>Move stop to entry (${trade.avg_entry ?? "—"}). Gaps or slippage can still lose.</span>
      </ForkChoiceButton>
      <ForkChoiceButton
        className="live-fork-btn"
        disabled={choose.isPending || !trade.can_exit}
        onChoose={() => submitChoice("exit")}
      >
        <span><kbd>3</kbd> Risk-reducing</span>
        <strong>Exit now</strong>
        <span>Sell the remaining {fork.remaining_quantity} shares at market.</span>
      </ForkChoiceButton>
    </div>;
}
