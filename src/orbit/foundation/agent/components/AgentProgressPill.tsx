import type { AgentStreamProgress } from "@/types/agentInlineCards";
import "./agentInlineCards.css";

interface AgentProgressPillProps {
  progress: AgentStreamProgress;
}

export function AgentProgressPill({ progress }: AgentProgressPillProps) {
  return (
    <div
      className="agent-progress-pill"
      role="status"
      aria-live="polite"
      data-state={progress.state}
    >
      <span className="agent-progress-dot" aria-hidden="true" />
      <span className="agent-progress-label">{progress.label}</span>
    </div>
  );
}
