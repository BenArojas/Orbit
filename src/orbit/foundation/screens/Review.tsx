import { useState } from "react";
import { RotateCw } from "lucide-react";
import { Button } from "@ui-sdk/react/button";
import { exportReviewLedger } from "@/services/reviewApi";
import type { ReviewSnapshot } from "@/types/review";
import { AgentMemory } from "../agent/AgentMemory";
import { useAgentCoachingTrigger } from "../agent/useAgentCoaching";
import { EquityCurveCard } from "../review/components/EquityCurveCard";
import { PerformanceOverview } from "../review/components/PerformanceOverview";
import { PerformanceSlices } from "../review/components/PerformanceSlices";
import { PlaybookResults } from "../review/components/PlaybookResults";
import { TradeReplayDialog } from "../review/components/TradeReplayDialog";
import { TradeStories } from "../review/components/TradeStories";
import { UnmatchedActivity } from "../review/components/UnmatchedActivity";
import { useReview } from "../review/useReview";
import "../review/review.css";

function triggerDownload(content: string, filename: string, mime: string) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

function ReviewSections({
  data, exporting, onExport, onDebrief, onReplay,
}: {
  data: ReviewSnapshot; exporting: boolean;
  onExport: (format: "csv" | "json") => void;
  onDebrief?: () => void; onReplay: (planId: string) => void;
}) {
  return <div className="review-sections">
    {!data.trades.length && !data.playbooks.length && <p className="review-empty">No Orbit trade stories yet. Playbook results appear after your first verified closed trade.</p>}
    {data.analytics && <PerformanceOverview summary={data.analytics.summary} exporting={exporting} onExport={onExport} onDebrief={onDebrief} />}
    {data.analytics && data.analytics.equity_curve.length > 0 && <EquityCurveCard points={data.analytics.equity_curve} />}
    {data.analytics && data.analytics.summary.closed_trades > 0 && (
      <PerformanceSlices discipline={data.analytics.discipline} byPosture={data.analytics.by_posture} byTimeOfDay={data.analytics.by_time_of_day} />
    )}
    {data.trades.length > 0 && <TradeStories trades={data.trades} onReplay={onReplay} />}
    {data.playbooks.length > 0 && <PlaybookResults playbooks={data.playbooks} />}
    <UnmatchedActivity items={data.unmatched} />
    <AgentMemory memory={data.memory} />
  </div>;
}

export default function Review() {
  const { data, isPending, isError, isFetching, refetch } = useReview();
  const openCoaching = useAgentCoachingTrigger();
  const [replayPlanId, setReplayPlanId] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);

  async function handleExport(format: "csv" | "json") {
    setExporting(true);
    try {
      const content = await exportReviewLedger(format);
      triggerDownload(content, `orbit-review-ledger.${format}`, format === "json" ? "application/json" : "text/csv;charset=utf-8");
    } finally {
      setExporting(false);
    }
  }

  return <div className="workspace-content review-workspace" data-agent-hidden>
    <header className="review-heading"><h1>Review</h1>
      {!isError && <Button type="button" aria-label="Refresh review" title="Refresh review" disabled={isFetching} onClick={() => void refetch()}><RotateCw size={16} aria-hidden="true" /></Button>}
    </header>
    {isPending && <p role="status">Loading review…</p>}
    {isError && <div className="review-error"><p role="alert">Review is unavailable. Try again.</p><Button onClick={() => void refetch()}>Retry review</Button></div>}
    {data && <ReviewSections data={data} exporting={exporting} onExport={(fmt) => void handleExport(fmt)} onDebrief={openCoaching ? () => openCoaching({ kind: "debrief" }) : undefined} onReplay={setReplayPlanId} />}
    <TradeReplayDialog planId={replayPlanId} onClose={() => setReplayPlanId(null)} />
  </div>;
}
