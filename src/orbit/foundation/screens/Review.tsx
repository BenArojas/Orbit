import { useState } from "react";
import { Link } from "react-router-dom";
import { RotateCw } from "lucide-react";
import { Button } from "@ui-sdk/react/button";
import { usePaperBrokerStatus } from "@/hooks/usePaperBrokerConnection";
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

function ReviewDisconnected() {
  return <section className="foundation-card review-disconnected" aria-label="Connect account for Review">
    <h2>Connect an account to view Review</h2>
    <p>Trade stories, performance metrics, and broker fills are strictly scoped to your active account so paper and live histories never mix.</p>
    <p><Link to="/settings#paper-broker" className="review-connect-link">Connect IB Gateway or TWS in Settings</Link></p>
  </section>;
}

function ReviewSections({
  data, exporting, onExport, onDebrief, onReplay,
}: {
  data: ReviewSnapshot; exporting: boolean;
  onExport: (format: "csv" | "json") => void;
  onDebrief?: () => void; onReplay: (planId: string) => void;
}) {
  if (data.connected === false) return <ReviewDisconnected />;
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

function ReviewHeader({ data, isError, isFetching, onRefresh }: {
  data?: ReviewSnapshot; isError: boolean; isFetching: boolean; onRefresh: () => void;
}) {
  return <header className="review-heading">
    <div className="review-heading-title"><h1>Review</h1>
      {data?.connected && data.account_mode && data.account_mode !== "disconnected" && (
        <span className="review-scope-badge" data-mode={data.account_mode}>
          {data.account_mode === "live" ? "Live account" : "Paper account"}
        </span>
      )}
    </div>
    {!isError && <Button type="button" aria-label="Refresh review" title="Refresh review" disabled={isFetching} onClick={onRefresh}><RotateCw size={16} aria-hidden="true" /></Button>}
  </header>;
}

export default function Review() {
  const { status } = usePaperBrokerStatus();
  const broker = status.isError ? undefined : status.data;
  const mode = !broker?.connected || broker.account_mode === "unknown" ? "disconnected" : broker.account_mode;
  const scope = broker ? `${mode}:${broker.connection_id ?? broker.connected_port ?? ""}` : "checking";
  return <AccountReview key={scope} scope={scope} mode={broker ? mode : undefined} />;
}

function AccountReview({ scope, mode }: { scope: string; mode?: string }) {
  const query = useReview(scope);
  const { isError, isFetching, refetch } = query;
  const snapshot = query.data;
  const data = !isError && query.isFetchedAfterMount && (!mode || snapshot?.account_mode === mode)
    ? snapshot : undefined;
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
    <ReviewHeader data={data} isError={isError} isFetching={isFetching} onRefresh={() => void refetch()} />
    {!data && !isError && <p role="status">Loading review…</p>}
    {isError && <div className="review-error"><p role="alert">Review is unavailable. Try again.</p><Button onClick={() => void refetch()}>Retry review</Button></div>}
    {data && (
      <ReviewSections
        data={data}
        exporting={exporting}
        onExport={(fmt) => void handleExport(fmt)}
        onDebrief={openCoaching ? () => openCoaching({ kind: "debrief" }) : undefined}
        onReplay={(planId) => setReplayPlanId(planId)}
      />
    )}
    {data?.connected && replayPlanId && <TradeReplayDialog planId={replayPlanId} onClose={() => setReplayPlanId(null)} />}
  </div>;
}
