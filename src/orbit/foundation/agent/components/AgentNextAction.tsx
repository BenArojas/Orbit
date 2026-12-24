import { useState } from "react";
import { ArrowUpRight } from "lucide-react";
import type { WorkspaceAction } from "@/types/agentActions";
import type { RegisteredReview, ReviewSnapshot } from "@/types/agentReview";
import type { DockExchange } from "@/types/orbitChat";
import { agentNextStep } from "../domain/agentNextStep";
import { requestedBudget } from "../domain/requestedBudget";

export function AgentNextAction({ target, snapshot, onOpen, exchange }: {
  exchange?: DockExchange;
  target: RegisteredReview;
  snapshot: ReviewSnapshot;
  onOpen: (action: WorkspaceAction) => void;
}) {
  const [unavailable, setUnavailable] = useState(false);
  const choice = exchange?.reply?.status === "answered" ? exchange.reply.action : undefined;
  const step = agentNextStep(target, snapshot, Date.now(), choice);
  const budget = choice === "editPlan" && exchange ? requestedBudget(exchange.question) : undefined;
  if (unavailable) return <p role="status">The workspace changed. Review it again to continue.</p>;
  if (!step || exchange?.reply?.status === "blocked") return null;
  function accept(action: WorkspaceAction) {
    const current = agentNextStep(target, snapshot, Date.now(), choice);
    if (current?.action !== action) {
      setUnavailable(true);
      return;
    }
    const ran = action === "draftSetupPlan"
      ? target.commands?.run(action, snapshot.alert_proposal ?? undefined, budget, snapshot.draft_proposal ?? undefined)
      : target.commands?.run(action, snapshot.alert_proposal ?? undefined, budget);
    if (!ran) {
      setUnavailable(true);
      return;
    }
    onOpen(action);
  }
  return <>
    {exchange?.reply?.status === "unavailable" && <small>From Orbit’s local review</small>}
    <button className="agent-next-action" type="button" onClick={() => accept(step.action)}>
      {budget ? `Preview risk budget of $${budget}` : step.label} <ArrowUpRight aria-hidden="true" size={15} />
    </button>
  </>;
}
