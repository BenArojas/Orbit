import { useState } from "react";
import { Button } from "@ui-sdk/react/button";
import { markSubmitAuthorized } from "@/lib/latencyMarks";
import { useAgentCoachingTrigger } from "../agent/useAgentCoaching";
import { RiskAddingButton } from "../safety";
import { planError, plansApi, type Plan } from "./api";
import { usePlanSubmission } from "./usePlanSubmission";
import { useScenarioTreeWatch, useScenarioTrees } from "./useScenarioTrees";
import type { ScenarioNodeLiveState, ScenarioTreeRecord } from "@/types/scenarios";

function ReadyBranchConfirm({ plan, reason }: { plan: Plan; reason: string | null }) {
  const { preview, submit } = usePlanSubmission(plan);
  const currentPreview = preview.data?.plan.revision === plan.revision ? preview.data : undefined;
  const holdRevision = `${plan.id}:${plan.revision}:${currentPreview?.checked_at ?? ""}`;
  return <div className="scenario-confirm" data-agent-hidden="">
    {reason && <p><strong>{reason}</strong></p>}
    <p>
      Saved rev {plan.revision}: limit ${plan.draft.entry} · budget ${plan.draft.risk_budget}
      {currentPreview && ` · Verified size: ${currentPreview.sizing.quantity} contracts ($${currentPreview.sizing.planned_risk} max risk)`}
    </p>
    {!currentPreview && <Button type="button" disabled={preview.isPending} onClick={() => preview.mutate()}>
      {preview.isPending ? "Checking preflight…" : "Check preflight to arm"}
    </Button>}
    {currentPreview && currentPreview.eligible && !submit.isPending && (
      <RiskAddingButton
        label="Hold 0.4s to submit branch"
        revision={holdRevision}
        onHoldStart={() => { void plansApi.prewarm(plan).catch(() => undefined); }}
        onAction={() => { markSubmitAuthorized(plan.id); submit.mutate(); }}
      />
    )}
    {currentPreview && !currentPreview.eligible && <p role="alert">Blocked: {currentPreview.blocks.join(", ")}</p>}
    {preview.error && <p role="alert">{planError(preview.error)}</p>}
    {submit.error && <p role="alert">{planError(submit.error)}</p>}
  </div>;
}

function ScenarioNodeRow({ node, plan }: { node: ScenarioNodeLiveState; plan?: Plan }) {
  const live = node.option_live;
  return <li className="scenario-node" data-surface={node.surface_state}>
    <strong>{node.label}</strong> ({node.branch_kind}) · <span>{node.surface_state.replace(/_/g, " ")}</span>
    {live && <p>
      Live bid/ask: {live.bid ?? "—"} / {live.ask ?? "—"} · Re-priced limit: ${live.suggested_limit} ·
      {live.contracts_for_budget} contracts (max loss ${live.max_loss})
      {live.estimated_payoff_at_target && ` · Est. target profit ~$${live.estimated_payoff_at_target}`}
    </p>}
    {live?.stop_alert && <p role="alert">Underlying crossed stop alert level.</p>}
    {node.surface_state === "ready_for_confirmation" && plan && (
      <ReadyBranchConfirm key={`${plan.id}:${plan.revision}`} plan={plan} reason={node.surface_reason} />
    )}
  </li>;
}

function ScenarioTreeCard({
  tree, plansById, onDelete,
}: {
  tree: ScenarioTreeRecord; plansById: Map<string, Plan>; onDelete: () => void;
}) {
  const [watching, setWatching] = useState(false);
  const openCoaching = useAgentCoachingTrigger();
  const { live, error, refresh } = useScenarioTreeWatch(tree.id, watching);
  const fallbackNodes = tree.nodes.map((n) => ({
    node_id: n.id, parent_node_id: n.parent_node_id, plan_id: n.plan_id,
    label: n.label, branch_kind: n.branch_kind, surface_state: "watching" as const,
    surface_reason: null, option_live: null,
  }));

  return <article className="foundation-card scenario-tree-card" data-agent-hidden="">
    <header className="option-editor-heading">
      <h3>{tree.name} · {tree.underlying_symbol}</h3>
      <div className="plan-actions">
        <Button type="button" onClick={() => setWatching((v) => !v)}>
          {watching ? "Stop watching tree" : "Watch scenario live"}
        </Button>
        {openCoaching && (
          <Button type="button" onClick={() => openCoaching({ kind: "critique", scenarioTreeId: tree.id })}>Devil's Advocate</Button>
        )}
        <Button type="button" onClick={refresh}>Refresh</Button>
        <Button type="button" onClick={onDelete}>Delete</Button>
      </div>
    </header>
    {live?.underlying_price != null && <p>Live {tree.underlying_symbol}: <strong>${live.underlying_price.toFixed(2)}</strong> · Never auto-executes</p>}
    {error != null && <p role="alert">{planError(error)}</p>}
    <ul>
      {(live?.nodes ?? fallbackNodes).map((node) => (
        <ScenarioNodeRow key={node.node_id} node={node} plan={plansById.get(node.plan_id)} />
      ))}
    </ul>
  </article>;
}

export function ScenarioTreePanel({ plans }: { plans: Plan[] }) {
  const { list, remove } = useScenarioTrees();
  const plansById = new Map(plans.map((p) => [p.id, p]));
  const items = list.data?.items ?? [];
  if (!items.length) return null;

  return <section aria-label="Scenario trees">
    <h2>Scenario trees (Primary + Ready Sub-Plans)</h2>
    <div className="plan-grid">
      {items.map((tree) => (
        <ScenarioTreeCard key={tree.id} tree={tree} plansById={plansById} onDelete={() => remove.mutate(tree.id)} />
      ))}
    </div>
  </section>;
}
