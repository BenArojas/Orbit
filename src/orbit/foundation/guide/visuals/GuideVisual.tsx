import type { GuideVisualId } from "@/types/guide";
import { WorkflowLoopSvg, ReviewMemorySvg } from "./WorkflowVisuals";
import { IdeasPipelineSvg, CompareRsSvg } from "./IdeasVisuals";
import { StockSizingSvg, WatchProximitySvg, TrustedHoldSvg } from "./PlansVisuals";
import { StopRailSvg, LiveForkFlattenSvg } from "./LiveVisuals";
import { AgentBoundarySvg } from "./AgentVisuals";
import "./visuals.css";

const VISUAL_CAPTIONS: Record<GuideVisualId, string> = {
  "workflow-loop": "End-to-end Orbit flow: local Python math and a paper-only gate back every screen.",
  "ideas-pipeline": "Market posture filters active playbooks before you inspect live streaming charts and alerts.",
  "compare-rs": "Normalized stock, SPY, and sector returns alongside an early-strength RS line.",
  "stock-sizing": "Share count is always floored at the worst executable limit price minus stop.",
  "watch-proximity": "Watch Price transitions live from waiting to eligible entry and locks past limit.",
  "trusted-hold": "Fresh send-time guardrails plus a 400 ms human hold protect every paper submission.",
  "stop-rail": "Risk-reducing edits take one click; widening requires a reason, limit check, and 400 ms hold.",
  "live-fork-flatten": "Target 1 choices never act silently on expiry, and Flatten never touches other holdings.",
  "review-memory": "Deduplicated SQLite records power trade stories, playbook stats, and opt-in Level 1 memory.",
  "agent-boundary": "The Agent transcribes and explains, while Python verifies data and blocks all order actions.",
};

function renderVisual(id: GuideVisualId) {
  switch (id) {
    case "workflow-loop": return <WorkflowLoopSvg />;
    case "ideas-pipeline": return <IdeasPipelineSvg />;
    case "compare-rs": return <CompareRsSvg />;
    case "stock-sizing": return <StockSizingSvg />;
    case "watch-proximity": return <WatchProximitySvg />;
    case "trusted-hold": return <TrustedHoldSvg />;
    case "stop-rail": return <StopRailSvg />;
    case "live-fork-flatten": return <LiveForkFlattenSvg />;
    case "review-memory": return <ReviewMemorySvg />;
    case "agent-boundary": return <AgentBoundarySvg />;
  }
}

export function GuideVisual({ id }: { id: GuideVisualId }) {
  return <figure className="guide-visual">
    {renderVisual(id)}
    <figcaption>{VISUAL_CAPTIONS[id]}</figcaption>
  </figure>;
}
