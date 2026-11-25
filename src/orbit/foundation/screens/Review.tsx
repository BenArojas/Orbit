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
    <div className="screen-heading"><h1>Learn from the trade.</h1><p>Your decisions deserve a record.</p></div>
    <p>Review includes fills Orbit observed or recovered from the broker. It does not import older trades.</p>
    <Button disabled={isFetching} onClick={() => void refetch()}>{isError ? "Retry review" : "Refresh review"}</Button>
    {isPending && <p role="status">Loading review…</p>}
    {isError && <p role="alert">Review is unavailable. Try again.</p>}
    {data && <>
      <TradeStories trades={data.trades} />
      <PlaybookResults playbooks={data.playbooks} />
      <UnmatchedActivity items={data.unmatched} />
      <AgentMemory memory={data.memory} />
    </>}
  </div>;
}
