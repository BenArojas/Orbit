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

export function AgentReviewCard({ target, review, connected, provider, occupied, onClear, onFocus }: {
  target: RegisteredReview; review: ReturnType<typeof useAgentReview>; connected: boolean; provider: string; occupied: boolean;
  onClear: () => void; onFocus: (finding: ReviewFinding) => void;
}) {
  const { current, previous, explanation, pending } = review;
  const observed = current?.observed_at ?? target.observedAt;
  const validObservation = observed && Number.isFinite(Date.parse(observed));
  const canExplain = current?.status === "ready" && !!current.review_id;
  return <section className="dock-coaching dock-review" aria-label="Context review">
    <header className="dock-coaching-header">
      <strong>{current?.label ?? target.label}</strong>
      <Button type="button" onClick={onClear}>Clear context</Button>
    </header>
    <p className="dock-coaching-privacy">{validObservation
      ? <>Observed <time dateTime={observed}>{new Date(observed).toLocaleString()}</time></>
      : "Observation time unavailable"}</p>
    {previous && <p className="dock-coaching-summary" role="status">Earlier review · {previous}. Review the current evidence again.</p>}
    <div className="dock-review-actions">
      <Button type="button" disabled={occupied || !!pending} onClick={review.run}>
        {pending === "local" ? "Reviewing…" : current ? "Refresh local review" : "Review locally"}
      </Button>
    </div>
    {current?.status === "changed" && <p role="status">Evidence changed. Refresh the local review.</p>}
    {current?.status === "unavailable" && <p role="status">Local review is unavailable.</p>}
    {current?.status === "insufficient" && <p role="status">Available evidence is insufficient for a provider explanation.</p>}
    {current?.findings.length ? <ul className="coaching-checks">{current.findings.map((finding, index) =>
      <Finding key={`${finding.code}-${index}`} finding={finding} onFocus={onFocus} />)}</ul> : null}
    {canExplain && <div className="dock-review-explain">
      <p className="dock-coaching-privacy">{connected
        ? `For a review question, ${provider} receives your message, aliases and categories of verified findings. Prices, plan sizes and identifiers from the review stay on this Mac.`
        : "Provider unavailable. Your local review is available above."}</p>
      <Button type="button" disabled={!connected || occupied || !!pending} onClick={() => { void review.explain(); }}>
        {pending === "explanation" ? "Requesting explanation…" : "Request provider explanation"}
      </Button>
    </div>}
    {explanation && <p className="dock-coaching-body agent-answer">
      {explanation.status === "answered" ? explanation.content : "Provider explanation unavailable."}
    </p>}
  </section>;
}
