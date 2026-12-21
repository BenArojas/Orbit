import { Button } from "@ui-sdk/react/button";
import type { CoachingCheck } from "@/types/agent";
import type { CoachingResult } from "./useAgentCoaching";
import { AgentAnswer } from "./components/AgentAnswer";

function CheckList({ checks }: { checks: readonly CoachingCheck[] }) {
  if (!checks.length) return null;
  return <ul className="coaching-checks" aria-label="Coaching checks">
    {checks.map((check, idx) => (
      <li key={`${check.category}-${idx}`} data-severity={check.severity}>
        <strong>{check.title}</strong>
        <p>{check.detail}</p>
      </li>
    ))}
  </ul>;
}

function coachingHeading(pending: boolean, result: CoachingResult | null): string {
  if (pending) return "Running read-only check…";
  if (result?.kind === "critique") return `Devil's Advocate · ${result.data.target_label}`;
  if (result?.kind === "debrief") return `End-of-Day Debrief · ${result.data.metrics.session_date}`;
  return "Coaching check";
}

export function AgentCoachingCard({
  result, pending, error, onDismiss,
}: {
  result: CoachingResult | null; pending: boolean; error: string | null; onDismiss: () => void;
}) {
  if (!pending && !error && !result) return null;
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
      {result.kind === "debrief" && (
        <p className="dock-coaching-summary">
          {result.data.metrics.closed_trades} closed · Net ${result.data.metrics.net_realized_usd}
          {result.data.metrics.average_r !== null ? ` · Avg ${result.data.metrics.average_r} R` : ""}
          {" · "}Followed plan: {result.data.metrics.followed_plan_count}/{result.data.metrics.followed_plan_count + result.data.metrics.deviated_count}
          {result.data.metrics.unmatched_count > 0 ? ` · ${result.data.metrics.unmatched_count} unmatched` : ""}
        </p>
      )}
      <CheckList checks={result.data.checks} />
      <AgentAnswer coaching content={result.data.content} />
    </>}
  </section>;
}
