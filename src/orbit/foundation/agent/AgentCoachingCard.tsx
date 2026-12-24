import { Button } from "@ui-sdk/react/button";
import type { CoachingCheck } from "@/types/agent";
import { AgentAnswer } from "./components/AgentAnswer";
import { AgentBentoGrid } from "./components/AgentBentoGrid";
import { AgentSeverityTag } from "./components/AgentSeverityTag";
import { buildDebriefBentoTiles, buildPreMarketBentoTiles } from "./domain/dockBentoMetrics";
import type { CoachingResult } from "./useAgentCoaching";

function CheckList({ checks }: { checks: readonly CoachingCheck[] }) {
  if (!checks.length) return null;
  return <ul className="coaching-checks" aria-label="Coaching checks">
    {checks.map((check, idx) => (
      <li key={`${check.category}-${idx}`} data-severity={check.severity}>
        <div className="agent-finding-head">
          <strong>{check.title}</strong>
          <AgentSeverityTag severity={check.severity} />
        </div>
        <p>{check.detail}</p>
      </li>
    ))}
  </ul>;
}

function coachingHeading(pending: boolean, result: CoachingResult | null): string {
  if (pending) return "Running read-only check…";
  if (result?.kind === "critique") return `Devil's Advocate · ${result.data.target_label}`;
  if (result?.kind === "debrief") return `End-of-Day Debrief · ${result.data.metrics.session_date}`;
  if (result?.kind === "brief") {
    const day = result.data.pre_market?.session_date ?? result.data.debrief?.session_date ?? "";
    return result.data.phase === "pre_market" ? `Morning Brief · ${day}` : `End-of-Day Debrief · ${day}`;
  }
  return "Coaching check";
}

function BriefEmptyState({ disabled, debriefDisabled, onMorningBrief, onDebrief }: {
  disabled: boolean; debriefDisabled: boolean; onMorningBrief?: () => void; onDebrief?: () => void;
}) {
  return (
    <section className="dock-tab-empty" aria-label="Session Brief" data-agent-hidden="">
      <h3>Session Brief</h3>
      <p>Run a read-only check for market posture, active plans, alerts, or end-of-day execution adherence.</p>
      <div className="dock-tab-empty-actions">
        {onMorningBrief && <Button type="button" disabled={disabled} onClick={onMorningBrief}>Run Morning Brief</Button>}
        {onDebrief && <Button type="button" disabled={debriefDisabled} onClick={onDebrief}>Run EOD Debrief</Button>}
      </div>
    </section>
  );
}

export interface AgentCoachingCardProps {
  result: CoachingResult | null;
  pending: boolean;
  error: string | null;
  onDismiss: () => void;
  showEmptyState?: boolean;
  actionsDisabled?: boolean;
  debriefDisabled?: boolean;
  onRunMorningBrief?: () => void;
  onRunDebrief?: () => void;
}

export function AgentCoachingCard({
  result, pending, error, onDismiss, showEmptyState = false,
  actionsDisabled = false, debriefDisabled = false, onRunMorningBrief, onRunDebrief,
}: AgentCoachingCardProps) {
  if (!pending && !error && !result) {
    return showEmptyState
      ? <BriefEmptyState disabled={actionsDisabled} debriefDisabled={debriefDisabled} onMorningBrief={onRunMorningBrief} onDebrief={onRunDebrief} />
      : null;
  }
  const debriefMetrics = result?.kind === "debrief" ? result.data.metrics : result?.kind === "brief" ? result.data.debrief : null;
  const preMarketMetrics = result?.kind === "brief" ? result.data.pre_market : null;
  return <section className="dock-coaching" aria-label="Read-only agent coaching" data-agent-hidden="">
    <header className="dock-coaching-header">
      <strong>{coachingHeading(pending, result)}</strong>
      {!pending && <Button type="button" onClick={onDismiss}>Dismiss</Button>}
    </header>
    {error && <p role="alert">{error}</p>}
    {result && <>
      <p className="dock-coaching-privacy">
        Read-only · Positions {result.data.shared_positions ? "shared" : "private"} · History {result.data.used_memory ? "included" : "excluded"}
      </p>
      {preMarketMetrics && <AgentBentoGrid tiles={buildPreMarketBentoTiles(preMarketMetrics)} ariaLabel="Morning brief metrics" />}
      {debriefMetrics && <AgentBentoGrid tiles={buildDebriefBentoTiles(debriefMetrics)} ariaLabel="End-of-day debrief metrics" />}
      <CheckList checks={result.data.checks} />
      <AgentAnswer coaching content={result.data.content} />
    </>}
  </section>;
}
