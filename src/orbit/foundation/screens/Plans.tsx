import { lazy, Suspense, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { planError, plansApi, type Plan } from "../plans/api";
import { SharedRisk } from "../plans/SharedRisk";
import { PLANS_KEY } from "../plans/planKeys";
import { PlanEditor } from "../plans/PlanEditor";
import { PlanCard } from "../plans/PlanCard";
import { OptionsCopilotBuilder } from "../plans/OptionsCopilotBuilder";
import { ScenarioTreePanel } from "../plans/ScenarioTreePanel";
import { PlansEmptyState } from "../plans/PlansEmptyState";
import { PlansHeader } from "../plans/PlansHeader";
import { useAgentWorkspaceTicker } from "../agent/useAgentWorkspaceTicker";
import { ChartPlanWorkspace } from "../plans/ChartPlanWorkspace";
import { CHART_PLAN_DRAFTS_KEY, chartPlanDrafts } from "@/services/chartPlanDrafts";
import { ideasApi, type Candidate } from "../ideas/api";
import { TickerSearch } from "../components/TickerSearch";
import type { ChartPlanDraft } from "@/types/chartPlanDraft";
import "../ideas/ideas.css";
import "../plans/plans.css";

const IdeasChart = lazy(() => import("../ideas/IdeasChart"));

function useWorkingDrafts() {
  return useQuery({ queryKey: CHART_PLAN_DRAFTS_KEY, queryFn: chartPlanDrafts.list, retry: false });
}

function WorkingDrafts({ drafts, reopen }: { drafts: ReturnType<typeof useWorkingDrafts>; reopen: (draft: ChartPlanDraft) => void }) {
  if (drafts.error) return <p role="alert">Couldn’t load working drafts. <Button onClick={() => void drafts.refetch()}>Retry</Button></p>;
  if (!drafts.data?.items.length) return null;
  return <section className="chart-plan-saved" aria-label="Working drafts">
    <h2>Working drafts</h2>
    {drafts.data.items.map((draft) => <Button key={draft.id} onClick={() => reopen(draft)}>
      Reopen {draft.fields.symbol} draft
    </Button>)}
  </section>;
}

function StockPlanScreen({ stock, draft, plan, close }: {
  stock: Candidate; draft?: ChartPlanDraft; plan?: Plan; close: () => void;
}) {
  return <div className="workspace-content plans-workspace ideas-workspace">
    <ChartPlanWorkspace instrument={stock} initialDraft={draft} existingPlan={plan} startOpen
      onClose={close} onSaved={close}
      chart={(draftPanel, draftAction, planLevels) => <Suspense fallback={<p role="status">Loading chart…</p>}><IdeasChart name={stock} draftPanel={draftPanel} draftAction={draftAction} planLevels={planLevels} /></Suspense>} />
  </div>;
}

function NewPlanStart({ candidates, onStock, onOption, onCopilot, close }: {
  candidates: Candidate[]; onStock: (stock: Candidate) => void; onOption: () => void; onCopilot: () => void; close: () => void;
}) {
  return <section className="new-plan-start foundation-card" aria-label="New plan">
    <h2>New plan</h2>
    <TickerSearch label="Search ticker" candidates={candidates} onSelect={onStock} />
    <div className="plan-actions">
      <Button onClick={onCopilot}>Options Copilot (Guided)</Button>
      <Button onClick={onOption}>Plan an option</Button>
      <Button onClick={close}>Cancel</Button>
    </div>
  </section>;
}

export default function Plans() {
  const plans = useQuery({ queryKey: PLANS_KEY, queryFn: plansApi.list, retry: false });
  const drafts = useWorkingDrafts();
  const guardCheck = useMutation({
    mutationFn: plansApi.checkArmedGuardrails,
    onSuccess: () => void plans.refetch(),
  });
  const [searchParams, setSearchParams] = useSearchParams();
  const [editing, setEditing] = useState<Plan | "new" | "option" | "copilot" | null>(null);
  const [workingDraft, setWorkingDraft] = useState<ChartPlanDraft | null>(null);
  const [stock, setStock] = useState<Candidate | null>(null);
  useEffect(() => {
    const cid = Number(searchParams.get("draftConid"));
    const sym = searchParams.get("draftSymbol");
    if (Number.isFinite(cid) && cid > 0 && sym) {
      setStock({ conid: cid, symbol: sym.toUpperCase(), name: null, lists: [], leader: false });
      setSearchParams({}, { replace: true });
    }
  }, [searchParams, setSearchParams]);
  const revision = typeof editing === "object" && editing?.draft.instrument === "stock" ? editing : null;
  const pool = useQuery({ queryKey: ["ideas", "candidates"], queryFn: ideasApi.candidates, enabled: !!revision || editing === "new", retry: false });
  const candidates = pool.data?.items ?? [];
  const conid = workingDraft?.fields.conid ?? revision?.draft.conid;
  const savedSymbol = useQuery({ queryKey: ["plan-symbol", revision?.draft], queryFn: () => plansApi.size(revision!.draft),
    enabled: !!revision && !candidates.some((item) => item.conid === conid), retry: false });
  const ticker = stock?.symbol ?? workingDraft?.fields.symbol ??
    candidates.find((item) => item.conid === conid)?.symbol ?? savedSymbol.data?.symbol ?? null;
  useAgentWorkspaceTicker(ticker);
  const close = () => { setStock(null); setWorkingDraft(null); setEditing(null); };
  if (stock || conid) return <StockPlanScreen key={workingDraft?.id ?? revision?.id ?? stock?.conid}
    stock={stock ?? { conid: conid!, symbol: ticker ?? `Contract ${conid}`, name: null, lists: [], leader: false }}
    draft={workingDraft ?? undefined} plan={revision ?? undefined} close={close} />;
  const empty = plans.isSuccess && drafts.isSuccess && !plans.data.items.length && !drafts.data.items.length;
  return <div className="workspace-content plans-workspace">
    <PlansHeader onNew={empty && !editing ? undefined : () => setEditing("new")} checking={guardCheck.isPending}
      onReload={() => { setEditing(null); void plans.refetch(); }} onCheckGuards={() => guardCheck.mutate()} />
    <p id="hold-help" className="sr-only">Hold the mouse button, Space, or Enter for 400 milliseconds to confirm a risk-adding paper order. Releasing, losing focus, or changing the plan cancels the hold.</p>
    {guardCheck.error && <p role="alert">{planError(guardCheck.error)}</p>}
    {guardCheck.data?.message && <p role="alert">{guardCheck.data.message}</p>}
    {editing === "new" && <NewPlanStart candidates={candidates} onStock={setStock} onOption={() => setEditing("option")} onCopilot={() => setEditing("copilot")} close={close} />}
    {editing === "copilot" && <OptionsCopilotBuilder onCreated={() => { setEditing(null); void plans.refetch(); }} onClose={close} />}
    {editing && editing !== "new" && editing !== "copilot" && <PlanEditor key={editing === "option" ? "option" : `${editing.id}:${editing.revision}`} plan={editing === "option" ? undefined : editing} close={close} />}
    {empty && !editing && <PlansEmptyState onStock={() => setEditing("new")} onOption={() => setEditing("option")} />}
    <ScenarioTreePanel plans={plans.data?.items ?? []} />
    <WorkingDrafts drafts={drafts} reopen={setWorkingDraft} />
    <PlanLists plans={plans} edit={setEditing} />
  </div>;
}

function PlanLists({ plans, edit }: { plans: { data?: { items: Plan[] }; error: unknown; isPending: boolean }; edit: (plan: Plan) => void }) {
  if (plans.error && !plans.data) return <p role="alert">{planError(plans.error)}</p>;
  if (plans.isPending) return <p role="status">Loading plans…</p>;
  const items = plans.data?.items ?? [];
  const draftable = items.filter((plan) => !plan.order_state || plan.order_state.status === "not_submitted");
  if (!items.length) return null;
  return <>
    {draftable.length > 0 && <SharedRisk key={draftable.map((plan) => `${plan.id}:${plan.revision}`).join(",")} plans={draftable} />}
    {[false, true].map((watching) => {
      const list = items.filter((plan) => !!plan.draft.watching === watching);
      if (!list.length) return null;
      const label = watching ? "Plans you're watching" : "Draft plans";
      return <section key={label} aria-label={label}>
        <h2>{label}</h2>
        <div className="plan-grid">{list.map((plan) =>
          <PlanCard key={`${plan.id}:${plan.revision}`} plan={plan} edit={() => edit(plan)} />)}</div>
      </section>;
    })}
  </>;
}
