import { useRef, useState } from "react";
import { Ellipsis, GitFork, Radio } from "lucide-react";
import { Button } from "@ui-sdk/react/button";
import { markSubmitAuthorized } from "@/lib/latencyMarks";
import { useWorkspaceReview } from "../agent/useAgentReviewWorkspace";
import { RiskAddingButton } from "../safety";
import { planError, plansApi, type Plan } from "./api";
import { QueryReadStatus } from "../components/QueryReadStatus";
import { usePlanSubmission } from "./usePlanSubmission";
import { useScenarioTreeWatch, useScenarioTrees } from "./useScenarioTrees";
import { ScenarioBuilder } from "./components/ScenarioBuilder";
import type { ScenarioNodeLiveState, ScenarioNodeRecord, ScenarioTreeRecord } from "@/types/scenarios";

function ReadyBranchConfirm({ plan, reason }: { plan: Plan; reason: string | null }) {
  const { preview, submit } = usePlanSubmission(plan);
  const currentPreview = preview.data?.plan.revision === plan.revision ? preview.data : undefined;
  const holdRevision = `${plan.id}:${plan.revision}:${currentPreview?.checked_at ?? ""}`;
  return <div className="scenario-confirm" data-agent-hidden="">
    {reason && <p><strong>{reason}</strong></p>}
    <p>
      Saved rev {plan.revision}: limit ${plan.draft.entry} · budget ${plan.draft.risk_budget}
      {currentPreview && ` · Verified size: ${currentPreview.sizing.quantity} ${plan.draft.instrument === "stock" ? "shares" : "contracts"} ($${currentPreview.sizing.planned_risk} planned risk)`}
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

function ScenarioNodeRow({ saved, node, plan }: { saved: ScenarioNodeRecord; node?: ScenarioNodeLiveState; plan?: Plan }) {
  const current = node && plan && node.plan_id === plan.id && node.plan_revision === plan.revision ? node : null;
  const live = current?.option_live;
  const reference = saved.branch_kind === "primary" && plan?.draft.instrument === "stock";
  const status = reference && (!node || current?.surface_state === "watching") ? "Reference plan"
    : current?.surface_state.replace(/_/g, " ") ?? (node ? "Refresh to check this revision" : "Saved");
  const condition = saved.trigger_condition && { above: "≥", below: "≤", at_level: "near" }[saved.trigger_condition];
  return <li className="scenario-node" data-review-node={saved.id} tabIndex={-1} data-surface={current?.surface_state ?? "inactive"}>
    <div className="scenario-node-row">
      <strong>{saved.label}</strong>
      <b className="scenario-level" data-agent-trigger={condition && saved.trigger_price ? "" : undefined} data-review-field="trigger" tabIndex={-1} data-direction={saved.trigger_condition}>
        {condition && saved.trigger_price ? `${condition} $${saved.trigger_price}` : saved.branch_kind.replace(/_/g, " ")}
      </b>
      {plan && <span>{plan.draft.instrument === "stock" ? "Stock" : plan.draft.spread ? "Spread" : "Option"} ·
        limit ${plan.draft.entry} · rev {plan.revision}</span>}
      {plan && <b>${plan.draft.risk_budget} budget</b>}
    </div>
    {node && !reference && <div className="scenario-node-state">{status}</div>}
    {current?.surface_state === "inactive" && <p>{current.surface_reason}</p>}
    {live && <p>
      Bid/ask: {live.bid ?? "—"} / {live.ask ?? "—"} · Re-priced limit: ${live.suggested_limit} ·
      {live.contracts_for_budget} contracts (max loss ${live.max_loss})
      {live.estimated_payoff_at_target && ` · Est. target profit ~$${live.estimated_payoff_at_target}`}
    </p>}
    {live?.stop_alert && <p role="alert">Underlying crossed stop alert level.</p>}
    {current?.surface_state === "ready_for_confirmation" && plan && (
      <ReadyBranchConfirm key={`${plan.id}:${plan.revision}`} plan={plan} reason={current.surface_reason} />
    )}
  </li>;
}

function ScenarioActions({ onAdd, onDelete, refresh, onReview }: {
  onAdd?: () => void; onDelete: () => void; refresh: () => void; onReview?: () => void;
}) {
  const menu = useRef<HTMLDetailsElement>(null);
  const close = () => { if (menu.current) menu.current.open = false; };
  return <details className="scenario-actions" ref={menu}
    onBlur={e => { if (!e.currentTarget.contains(e.relatedTarget)) close(); }}
    onKeyDown={e => { if (e.key === "Escape") { close(); menu.current?.querySelector("summary")?.focus(); } }}>
    <summary aria-label="Scenario actions"><Ellipsis size={20} /></summary>
    <div onClick={close}>
      {onAdd && <Button type="button" onClick={onAdd}>Add alternative</Button>}
      <Button type="button" onClick={refresh}>Refresh</Button>
      {onReview && <Button type="button" onClick={onReview}>
        Devil's Advocate</Button>}
      <Button type="button" onClick={onDelete}>Delete</Button>
    </div>
  </details>;
}

function ScenarioTreeCard({
  tree, plansById, onDelete, onAdd, selected,
}: {
  tree: ScenarioTreeRecord; plansById: Map<string, Plan>; onDelete: () => void;
  onAdd?: () => void; selected: boolean;
}) {
  const [watching, setWatching] = useState(false);
  if (!selected && !watching) return null;
  return <ScenarioMonitor tree={tree} plansById={plansById} onDelete={onDelete} onAdd={onAdd}
    watching={watching} selected={selected} onToggle={() => setWatching(v => !v)} />;
}

function ScenarioMonitor({ tree, plansById, onDelete, onAdd, watching, selected, onToggle }: {
  tree: ScenarioTreeRecord; plansById: Map<string, Plan>; onDelete: () => void; onAdd?: () => void;
  watching: boolean; selected: boolean; onToggle: () => void;
}) {
  const { live, error, refresh, unavailable } = useScenarioTreeWatch(tree.id, watching);

  const article = useRef<HTMLElement>(null);
  const review = useScenarioReview(tree, plansById, selected, article, live?.checked_at);
  return <article ref={article} id={review.id} tabIndex={-1} className="foundation-card plan-card scenario-tree-card" data-agent-hidden="">
    <header className="option-editor-heading">
      <h3>{tree.name}{!tree.name.startsWith(tree.underlying_symbol) && ` · ${tree.underlying_symbol}`}</h3>
      <Button type="button" aria-pressed={watching} onClick={onToggle}>
        <Radio size={16} /> {watching ? "Stop watching" : "Watch live"}
      </Button>
      <ScenarioActions onAdd={tree.nodes.length < 7 ? onAdd : undefined}
        onDelete={onDelete} refresh={refresh} onReview={review.open} />
    </header>
    {live?.underlying_price != null && <p>{live.market_data_type === "delayed" ? "Delayed" : "Live"} {tree.underlying_symbol}: <strong>${live.underlying_price.toFixed(2)}</strong> · Never auto-executes</p>}
    {unavailable && <p role="status">Current quote unavailable. Confirmation is paused.</p>}
    {watching && !live && !unavailable && error == null && <p role="status">Waiting for a quote…</p>}
    {error != null && <p role="alert">{planError(error)}</p>}
    <ul>
      {tree.nodes.map((node) => (
        <ScenarioNodeRow key={node.id} saved={node} node={live?.nodes.find(n => n.node_id === node.id)} plan={plansById.get(node.plan_id)} />
      ))}
    </ul>
  </article>;
}

function useScenarioReview(tree: ScenarioTreeRecord, plansById: Map<string, Plan>, selected: boolean, article: React.RefObject<HTMLElement | null>, observedAt?: string) {
  const linked = tree.nodes.map((node) => plansById.get(node.plan_id));
  const complete = linked.length > 0 && linked.every(plan => plan != null);
  const triggers = tree.nodes.filter(node => node.trigger_condition && node.trigger_price);
  return useWorkspaceReview(!selected ? null : {
    label: tree.name, automatic: 5, evidenceKey: tree.updated_at, observedAt,
    ...(complete
      ? { selection: {
        kind: "scenario", scenario_tree_id: tree.id, updated_at: tree.updated_at,
        revisions: Object.fromEntries(linked.map((plan) => [plan.id, plan.revision])),
      } }
      : { findings: [{
        code: "missing_link", title: "Scenario link unavailable", severity: "warning",
        detail: "One or more linked plans are missing or still loading.",
        evidence: [], recheck: "Check the linked plans before reviewing the branch conditions.",
        field: null, node_id: null,
      }] }),
  }, complete && triggers.length === 1 ? {
    focusTrigger: () => article.current?.querySelector<HTMLElement>("[data-agent-trigger]")?.focus(),
  } : undefined);
}

export function ScenarioTreePanel({ plans }: { plans: Plan[] }) {
  const [editing, setEditing] = useState<string | null>(null);
  const [selected, setSelected] = useState("");
  const { list, remove } = useScenarioTrees();
  const plansById = new Map(plans.map((p) => [p.id, p]));
  const items = list.data?.items ?? [];
  const tree = items.find(t => t.id === editing);
  const current = items.find(t => t.id === selected) ?? items[0];
  const close = (savedId?: string) => {
    if (savedId) setSelected(savedId);
    setEditing(null);
  };
  return <section aria-label="Scenario trees" data-agent-hidden="">
    <header className="option-editor-heading scenario-toolbar">
      <h2><GitFork size={18} />Scenarios</h2>
      {!editing && items.length > 1 && <select aria-label="Saved scenarios" value={current.id}
        onChange={e => setSelected(e.target.value)}>
        {items.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select>}
      {!editing && <Button type="button" onClick={() => setEditing("new")}>New scenario</Button>}
    </header>
    <QueryReadStatus name="scenarios" query={list} />
    {remove.error && <p role="alert">{planError(remove.error)}</p>}
    {(editing === "new" || tree) && <ScenarioBuilder plans={plans} tree={tree} onClose={close} />}
    <div className="plan-grid">
      {items.map((tree) => (
        <ScenarioTreeCard key={tree.id} tree={tree} plansById={plansById} selected={!editing && tree.id === current.id}
          onAdd={!editing ? () => setEditing(tree.id) : undefined}
          onDelete={() => { if (editing === tree.id) setEditing(null); remove.mutate(tree.id); }} />
      ))}
    </div>
  </section>;
}
