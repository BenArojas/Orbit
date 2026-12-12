import { useState, type FormEvent } from "react";
import { Button } from "@ui-sdk/react/button";
import { ArrowDownRight, ArrowUpRight, Pencil, Plus, Trash2 } from "lucide-react";
import type { ScenarioBuilderProps, ScenarioDraft } from "@/types/scenarios";
import { planError, type Plan } from "../api";
import { useScenarioSymbols, useScenarioTrees } from "../useScenarioTrees";
import {
  buildScenario, compatiblePlans, initialScenario, planDescription, primarySelection,
  scenarioName, suggestedAlternative, underlying,
} from "../domain/scenarioBuilder";

function PlanPicker({ label, plans, value, symbols, onPick }: {
  label: string; plans: Plan[]; value: string; symbols: Map<number, string>; onPick: (id: string) => void;
}) {
  return <label>
    <select required aria-label={label} value={value} onChange={e => onPick(e.target.value)}>
      <option value="">Choose saved plan</option>
      {plans.map(p => <option key={p.id} value={p.id} disabled={!underlying(p)}>
        {planDescription(p, symbols.get(p.draft.conid), true)}{!underlying(p) && " · Missing underlying"}
      </option>)}
    </select>
  </label>;
}

function PlanFacts({ plan }: { plan?: Plan }) {
  if (!plan) return null;
  return <div className="scenario-facts" key={plan.id}>
    <span>Budget <b>${plan.draft.risk_budget}</b></span>
    <span>Limit <b>${plan.draft.entry}</b></span>
    <span>Rev {plan.revision}</span>
  </div>;
}

function PrimaryStep({ plans, tree, form }: ScenarioBuilderProps & { form: ReturnType<typeof useBuilder> }) {
  const { draft, symbols, primary, change, setIndex } = form;
  return <div className="scenario-step">
    <div className="scenario-caption"><b>1</b> Primary plan</div>
    {tree ? <h3>{draft.primaryLabel}</h3> :
      <PlanPicker label="Primary plan" plans={plans} value={draft.primaryPlanId} symbols={symbols}
        onPick={id => { setIndex(0); change(primarySelection(plans, id)); }} />}
    <PlanFacts plan={primary} />
    {primary && !tree && <label>Primary label
      <input required maxLength={120} value={draft.primaryLabel} onChange={e => change({ primaryLabel: e.target.value })} />
    </label>}
    {tree && <p>{tree.underlying_symbol} · {tree.nodes.length - 1} saved alternatives</p>}
  </div>;
}

function BranchPicker({ form, append }: { form: ReturnType<typeof useBuilder>; append: boolean }) {
  const { choices, draft: { alternatives }, index, setIndex, change } = form;
  if (append || choices.length < 2) return null;
  const unused = choices.filter(p => !alternatives.some(a => a.planId === p.id));
  const add = () => {
    change({ alternatives: [...alternatives, suggestedAlternative(unused.length === 1 ? unused[0] : undefined)] });
    setIndex(alternatives.length);
  };
  const remove = () => {
    setIndex(Math.max(0, index - 1));
    change({ alternatives: alternatives.filter((_, i) => i !== index) });
  };
  return <div className="scenario-branches" role="group" aria-label="Alternative paths">
    {alternatives.length > 1 && <select aria-label="Edit alternative" value={index} onChange={e => setIndex(Number(e.target.value))}>
      {alternatives.map((a, i) => <option key={i} value={i}>
        {i + 1}. {a.label || "New path"}{a.price && ` · ${a.condition === "above" ? "≥" : "≤"} $${a.price}`}
      </option>)}
    </select>}
    {unused.length > 0 && alternatives.length < 6 && alternatives.every(a => a.planId && a.price && a.label.trim()) &&
      <Button type="button" onClick={add}><Plus size={16} />Add path</Button>}
    {alternatives.length > 1 && <Button type="button" onClick={remove} aria-label="Remove alternative"><Trash2 size={16} /></Button>}
  </div>;
}

function useBuilder({ plans, tree, onClose }: ScenarioBuilderProps) {
  const [index, setIndex] = useState(0);
  const [draft, setDraft] = useState(() => {
    const initial = initialScenario(tree);
    if (!tree) return initial;
    const remaining = compatiblePlans(plans, tree.underlying_conid, tree.nodes.map(n => n.plan_id));
    return remaining.length === 1 ? { ...initial, alternatives: [suggestedAlternative(remaining[0])] } : initial;
  });
  const [error, setError] = useState("");
  const { create, addBranch } = useScenarioTrees();
  const primary = plans.find(p => p.id === draft.primaryPlanId);
  const ref = underlying(primary);
  const { symbols, symbol, sizing } = useScenarioSymbols(primary, tree?.underlying_symbol || ref?.symbol || "");
  if (ref && symbol) symbols.set(ref.conid, symbol);
  const used = tree?.nodes.map(n => n.plan_id) ?? [draft.primaryPlanId];
  const choices = compatiblePlans(plans, ref?.conid ?? 0, used);
  const pending = create.isPending || addBranch.isPending;
  const save = async (event: FormEvent) => {
    event.preventDefault();
    if (pending) return;
    try {
      const request = buildScenario({ ...draft, name: scenarioName(draft, symbol) }, plans, symbol);
      const saved = tree ? await addBranch.mutateAsync({ treeId: tree.id, branch: request.branches[0] })
        : await create.mutateAsync(request);
      onClose(saved.id);
    } catch (err) { setError(planError(err)); }
  };
  const change = (updates: Partial<ScenarioDraft>) => {
    setError("");
    setDraft(current => ({ ...current, ...updates }));
  };
  return { draft, change, primary, symbols, symbol, sizing, choices, save, pending, error, index, setIndex };
}

function AlternativeStep({ form }: { form: ReturnType<typeof useBuilder> }) {
  const { choices, symbols, draft: { alternatives }, index, change } = form;
  const current = alternatives[index];
  const available = choices.filter(p => !alternatives.some((a, i) => i !== index && a.planId === p.id));
  const selected = available.find(p => p.id === current.planId);
  const update = (next: typeof current) => change({ alternatives: alternatives.map((a, i) => i === index ? next : a) });
  return <div className="scenario-step" key={index}>
    <div className="scenario-caption"><b>2</b> Alternative {alternatives.length > 1 && index + 1}</div>
    <PlanPicker label={`Alternative ${index + 1} plan`} plans={available} symbols={symbols} value={current.planId}
      onPick={id => update(suggestedAlternative(available.find(p => p.id === id)))} />
    <PlanFacts plan={selected} />
    {selected && <label>Alternative label
      <input required maxLength={120} aria-label={`Alternative ${index + 1} label`} value={current.label}
        onChange={e => update({ ...current, label: e.target.value })} />
    </label>}
  </div>;
}

function ConditionStep({ form }: { form: ReturnType<typeof useBuilder> }) {
  const { draft: { alternatives }, index, change, symbol } = form;
  const a = alternatives[index];
  const update = (patch: Partial<typeof a>) =>
    change({ alternatives: alternatives.map((v, i) => i === index ? { ...v, ...patch } : v) });
  return <div className="scenario-step scenario-condition" key={index} data-direction={a.condition}>
    <div className="scenario-caption"><b>3</b> Watch {symbol || "price"}</div>
    <label>Underlying price
      <select value={a.condition} onChange={e => update({ condition: e.target.value === "above" ? "above" : "below" })}>
        <option value="above">At or above</option><option value="below">At or below</option>
      </select>
    </label>
    <label>Price ($)
      <span className="scenario-price">
        {a.condition === "above" ? <ArrowUpRight aria-hidden /> : <ArrowDownRight aria-hidden />}
        <input required inputMode="decimal" placeholder="Enter level" value={a.price} onChange={e => update({ price: e.target.value })} />
      </span>
    </label>
  </div>;
}

function ScenarioPath({ props, form }: { props: ScenarioBuilderProps; form: ReturnType<typeof useBuilder> }) {
  const { draft, primary, symbol, sizing, choices, index } = form;
  return <div className="scenario-path" aria-label="Scenario preview">
    <PrimaryStep {...props} form={form} />
    {!primary ? <p>Choose a primary plan to see matching alternatives.</p>
      : !symbol ? <p role="status">{sizing.isFetching ? "Checking underlying…" :
        <>Underlying unavailable. <Button type="button" onClick={() => void sizing.refetch()}>Retry</Button></>}</p>
      : !choices.length ? <p role="status">Save another plan for {symbol}. Options need a linked underlying.</p>
      : <>
        <AlternativeStep form={form} />
        {draft.alternatives[index].planId && <ConditionStep form={form} />}
      </>}
  </div>;
}

export function ScenarioBuilder(props: ScenarioBuilderProps) {
  const form = useBuilder(props);
  const { draft, change, symbol, primary, choices, pending, error } = form;
  const { plans, tree, onClose } = props;
  const complete = draft.alternatives.every(a => a.planId && a.label.trim() && a.price.trim());
  return <form className="foundation-card scenario-builder" aria-label="Scenario builder" onSubmit={form.save} data-agent-hidden="">
    <fieldset disabled={pending}>
      <header className="scenario-head">
        {tree ? <h3>{tree.name}</h3> : <label className="scenario-name">
          <input aria-label="Scenario name" maxLength={120} placeholder={scenarioName(draft, symbol) || "New scenario"} value={draft.name}
            onFocus={() => { if (!draft.name && symbol) change({ name: scenarioName(draft, symbol) }); }}
            onChange={e => change({ name: e.target.value })} />
          <Pencil size={15} aria-hidden />
        </label>}
        <BranchPicker form={form} append={!!tree} />
      </header>
      {plans.length < 2 ? <p>Save two plans for the same underlying to start a scenario.</p>
        : <ScenarioPath props={props} form={form} />}
      {error && <p role="alert">{error}</p>}
      <footer>
        <span>Separate budgets · No orders on save</span>
        <Button type="button" onClick={() => onClose()}>Cancel</Button>
        <Button type="submit" className="plans-new" disabled={pending || !primary || !symbol || !choices.length || !complete}>
          {pending ? "Saving…" : tree ? "Save alternative" : "Save scenario"}
        </Button>
      </footer>
    </fieldset>
  </form>;
}
