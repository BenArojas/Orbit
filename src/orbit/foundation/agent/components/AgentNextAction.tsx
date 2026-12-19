import { useState } from "react";
import { ArrowUpRight } from "lucide-react";
import type { RegisteredReview, ReviewSnapshot } from "@/types/agentReview";
import type { WorkspaceAction } from "@/types/agentActions";
import { agentNextStep } from "../domain/agentNextStep";

export function AgentNextAction({ target, snapshot, onOpen }: {
  target: RegisteredReview;
  snapshot: ReviewSnapshot;
  onOpen: (action: WorkspaceAction) => void;
}) {
  const [unavailable, setUnavailable] = useState(false);
  const step = agentNextStep(target, snapshot);
  if (unavailable) return <p role="status">The workspace changed. Review it again to continue.</p>;
  if (!step) return null;
  function accept(action: WorkspaceAction) {
    if (agentNextStep(target, snapshot)?.action !== action || !target.commands?.run(action, snapshot.alert_proposal ?? undefined)) {
      setUnavailable(true);
      return;
    }
    onOpen(action);
  }
  return <button className="agent-next-action" type="button" onClick={() => accept(step.action)}>
    {step.label} <ArrowUpRight aria-hidden="true" size={15} />
  </button>;
}
