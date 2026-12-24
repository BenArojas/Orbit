import type { ReactNode } from "react";
import { RefreshCw } from "lucide-react";
import { Button } from "@ui-sdk/react/button";
import type { WorkspaceAction } from "@/types/agentActions";
import type { AgentControl } from "@/types/agentControls";
import type { RegisteredReview, ReviewFinding } from "@/types/agentReview";
import { isIntradayTimeframe } from "@/types/chartTimeframe";
import { marketTimestamp } from "@/utils/marketTimestamp";
import { AgentAnswer } from "./components/AgentAnswer";
import { AgentBentoGrid } from "./components/AgentBentoGrid";
import { AgentNextAction } from "./components/AgentNextAction";
import { AgentSeverityTag } from "./components/AgentSeverityTag";
import { buildReviewBentoTiles } from "./domain/dockBentoMetrics";
import type { useAgentReview } from "./useAgentReview";

function Finding({ finding, onFocus }: { finding: ReviewFinding; onFocus: (finding: ReviewFinding) => void }) {
  return <li data-severity={finding.severity === "warning" ? "warn" : finding.severity}>
    <div className="agent-finding-head">
      <strong>{finding.title}</strong>
      <AgentSeverityTag severity={finding.severity} />
    </div>
    <p>{finding.detail}</p>
    {finding.evidence.length > 0 && <ul className="agent-finding-evidence">
      {finding.evidence.map((item, i) => <li key={i}>{item}</li>)}
    </ul>}
    {finding.recheck && <p className="agent-finding-recheck">Check next · {finding.recheck}</p>}
    {(finding.field || finding.node_id) && <Button type="button" onClick={() => onFocus(finding)}
      aria-label={`View evidence for ${finding.title}`}>View evidence</Button>}
  </li>;
}

function reviewCardTitle(target: RegisteredReview, label: string): string {
  if ("selection" in target && ["setup", "chart"].includes(target.selection.kind)) {
    return label.split(" · ").slice(1).join(" · ") || (target.selection.kind === "setup" ? "Setup review" : "Chart review");
  }
  return label;
}

function ReviewStatusMessages({ status, previous, pending }: {
  status?: "ready" | "insufficient" | "changed" | "unavailable";
  previous: boolean;
  pending: ReturnType<typeof useAgentReview>["pending"];
}) {
  return <>
    {previous && !status && !pending && <p role="status">Updating setup details…</p>}
    {status === "changed" && <p role="status">Setup data updated — click Refresh for the latest check.</p>}
    {status === "unavailable" && <p role="status">Live setup snapshot expired — click Refresh or ask a question below.</p>}
    {status === "insufficient" && <p role="status">Still loading market bars — you can already ask questions below.</p>}
  </>;
}

function ReviewObservationLine({ target, observed, pending }: {
  target: RegisteredReview;
  observed?: string | null;
  pending: ReturnType<typeof useAgentReview>["pending"];
}) {
  if (pending === "local") return <p role="status">Checking rule breakdown…</p>;
  if (!observed || !Number.isFinite(Date.parse(observed))) return null;
  const sessionDate = "selection" in target && target.selection.kind === "chart" &&
    !!target.selection.timeframe && !isIntradayTimeframe(target.selection.timeframe);
  return <p className="dock-coaching-privacy">Observed <time dateTime={observed}>{marketTimestamp(Date.parse(observed), sessionDate)}</time></p>;
}

export interface AgentReviewCardProps {
  controls?: AgentControl[];
  includeHistory: boolean;
  starters?: ReactNode;
  target: RegisteredReview;
  review: ReturnType<typeof useAgentReview>;
  connected: boolean;
  provider: string;
  occupied: boolean;
  onOpen: (action: WorkspaceAction) => void;
  onClear: () => void;
  onFocus: (finding: ReviewFinding) => void;
}

export function AgentReviewCard({
  target, review, connected, provider, occupied, onClear, onFocus, onOpen, starters, includeHistory, controls,
}: AgentReviewCardProps) {
  const { current, previous, explanation, pending } = review;
  const exchanges = review.dialogue.exchanges;
  const latest = exchanges[exchanges.length - 1];
  const canExplain = current?.status === "ready" && !!current.review_id;
  const findings = current?.findings ?? [];
  const title = reviewCardTitle(target, current?.label ?? target.label);

  return <section className="dock-coaching dock-review" aria-label="Context review">
    <header className="dock-coaching-header">
      <strong>{title}</strong>
      <Button type="button" aria-label="Refresh local review" title="Refresh local review" disabled={occupied || !!pending} onClick={review.run}>
        <RefreshCw size={14} aria-hidden="true" />
      </Button>
      <Button type="button" onClick={onClear}>Clear context</Button>
    </header>
    <ReviewObservationLine target={target} observed={current?.observed_at ?? target.observedAt} pending={pending} />
    <AgentBentoGrid tiles={buildReviewBentoTiles(target, current)} ariaLabel="Rule audit summary" />
    <ReviewStatusMessages status={current?.status} previous={!!previous} pending={pending} />
    {findings.length > 0 && <ul className="coaching-checks">{findings.map((f, i) => <Finding key={`${f.code}-${i}`} finding={f} onFocus={onFocus} />)}</ul>}
    {canExplain && connected && explanation?.status !== "answered" && <div className="dock-review-explain">
      <Button type="button" disabled={occupied || !!pending} title={`Share your question and verified finding categories with ${provider}`}
        onClick={() => { void review.explain(undefined, includeHistory, controls); }}>{pending === "explanation" ? "Thinking…" : "Explain this to me"}</Button>
    </div>}
    {current && exchanges.length > 0 && <ol className="agent-review-exchanges">{exchanges.map(({ id, question, reply }) => <li key={id}>
      <p className="dock-message dock-question">{question}</p>
      {reply ? <AgentAnswer coaching content={reply.content} /> : <p className="dock-pending">Thinking…</p>}
    </li>)}</ol>}
    {current && !pending && !occupied && <AgentNextAction key={latest?.id ?? current.review_id} exchange={latest} target={target} snapshot={current} onOpen={onOpen} />}
    {starters}
  </section>;
}
