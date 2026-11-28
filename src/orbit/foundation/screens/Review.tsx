import { RotateCw } from "lucide-react";
import { AgentMemory } from "../agent/AgentMemory";
import { Button } from "@ui-sdk/react/button";
import { TradeStories } from "../review/components/TradeStories";
import { PlaybookResults } from "../review/components/PlaybookResults";
import { UnmatchedActivity } from "../review/components/UnmatchedActivity";
import { useReview } from "../review/useReview";
import "../review/review.css";

export default function Review() {
  const { data, isPending, isError, isFetching, refetch } = useReview();
  return <div className="workspace-content review-workspace" data-agent-hidden>
    <header className="review-heading"><h1>Review</h1>
      {!isError && <Button type="button" aria-label="Refresh review" title="Refresh review" disabled={isFetching} onClick={() => void refetch()}><RotateCw size={16} aria-hidden="true" /></Button>}
    </header>
    {isPending && <p role="status">Loading review…</p>}
    {isError && <div className="review-error"><p role="alert">Review is unavailable. Try again.</p><Button onClick={() => void refetch()}>Retry review</Button></div>}
    {data && <div className="review-sections">
      {!data.trades.length && !data.playbooks.length && <p className="review-empty">No Orbit trade stories yet. Playbook results appear after your first verified closed trade.</p>}
      {data.trades.length > 0 && <TradeStories trades={data.trades} />}
      {data.playbooks.length > 0 && <PlaybookResults playbooks={data.playbooks} />}
      <UnmatchedActivity items={data.unmatched} />
      <AgentMemory memory={data.memory} />
    </div>}
  </div>;
}
