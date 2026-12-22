import type { AgentControl } from "@/types/agentControls";
import { marketTimestamp } from "@/utils/marketTimestamp";
import { isIntradayTimeframe } from "@/types/chartTimeframe";
import type { ReactNode } from "react";
import type { WorkspaceAction } from "@/types/agentActions";
import { AgentNextAction } from "./components/AgentNextAction";
import { AgentAnswer } from "./components/AgentAnswer";
import { RefreshCw } from "lucide-react";
import { Button } from "@ui-sdk/react/button";
import type { RegisteredReview, ReviewFinding } from "@/types/agentReview";
import type { useAgentReview } from "./useAgentReview";

function Finding({ finding, onFocus }: { finding: ReviewFinding; onFocus: (finding: ReviewFinding) => void }) {
  return <li data-severity={finding.severity === "warning" ? "warn" : finding.severity}>
    <strong>{finding.title}</strong>
    <p>{finding.detail}</p>
    {finding.evidence.length > 0 && <p>{finding.evidence.join(" · ")}</p>}
    {finding.recheck && <p>Check next · {finding.recheck}</p>}
    {(finding.field || finding.node_id) && <Button type="button" onClick={() => onFocus(finding)}
      aria-label={`View evidence for ${finding.title}`}>View evidence</Button>}
  </li>;
}

export function AgentReviewCard({ target, review, connected, provider, occupied, onClear, onFocus, onOpen, starters, includeHistory, controls }: {
  controls?: AgentControl[];
  includeHistory: boolean;
  starters: ReactNode;
  target: RegisteredReview; review: ReturnType<typeof useAgentReview>; connected: boolean; provider: string; occupied: boolean;
  onOpen: (action: WorkspaceAction) => void;
  onClear: () => void; onFocus: (finding: ReviewFinding) => void;
}) {
  const { current, previous, explanation, pending } = review;
  const observed = current?.observed_at ?? target.observedAt;
  const validObservation = observed && Number.isFinite(Date.parse(observed));
  const sessionDate = "selection" in target && target.selection.kind === "chart" &&
    !!target.selection.timeframe && !isIntradayTimeframe(target.selection.timeframe);
  const exchanges = review.dialogue.exchanges;
  const latest = exchanges[exchanges.length - 1];
  const canExplain = current?.status === "ready" && !!current.review_id;
  const findings = current?.findings ?? [];
  const split = starters && findings.length > 1 ? 1 : findings.length;
  const label = current?.label ?? target.label;
  const title = "selection" in target && ["setup", "chart"].includes(target.selection.kind)
    ? label.split(" · ").slice(1).join(" · ") || (target.selection.kind === "setup" ? "Setup review" : "Chart review")
    : label;
  return <section className="dock-coaching dock-review" aria-label="Context review">
    <header className="dock-coaching-header">
      <strong>{title}</strong>
      <Button type="button" aria-label="Refresh local review" title="Refresh local review" disabled={occupied || !!pending} onClick={review.run}>
        <RefreshCw size={14} aria-hidden="true" />
      </Button>
      <Button type="button" onClick={onClear}>Clear context</Button>
    </header>
    {pending === "local" ? <p role="status">Checking the evidence…</p> : validObservation &&
      <p className="dock-coaching-privacy">Observed <time dateTime={observed}>{marketTimestamp(Date.parse(observed), sessionDate)}</time></p>}
    {previous && !current && !pending && <p role="status">The selection changed. Checking the current evidence…</p>}
    {current?.status === "changed" && <p role="status">Evidence changed. Refresh the local review.</p>}
    {current?.status === "unavailable" && <p role="status">Local review is unavailable.</p>}
    {current?.status === "insufficient" && <p role="status">Available evidence is insufficient for a provider explanation.</p>}
    {findings.length ? <ul className="coaching-checks">{findings.slice(0, split).map((finding, index) =>
      <Finding key={`${finding.code}-${index}`} finding={finding} onFocus={onFocus} />)}</ul> : null}
    {canExplain && <div className="dock-review-explain">
      {connected && explanation?.status !== "answered" && <Button type="button" disabled={occupied || !!pending}
        title={`Share your question and verified finding categories with ${provider}`}
        onClick={() => { void review.explain(undefined, includeHistory, controls); }}>
        {pending === "explanation" ? "Thinking…" : "Explain this to me"}
      </Button>}
    </div>}
    {current && <ol>{review.dialogue.exchanges.map(({ id, question, reply }) => <li key={id}>
      <p className="dock-message dock-question">{question}</p>
      {reply ? <AgentAnswer coaching content={reply.content} />
        : <p className="dock-pending">Thinking…</p>}
    </li>)}</ol>}
    {current && !pending && !occupied && <AgentNextAction key={latest?.id ?? current.review_id} exchange={latest} target={target} snapshot={current} onOpen={onOpen} />}
    {starters}
    {split < findings.length && <ul className="coaching-checks">{findings.slice(split).map((finding, index) =>
      <Finding key={finding.code + index} finding={finding} onFocus={onFocus} />)}</ul>}
  </section>;
}
