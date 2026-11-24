import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { planError, plansApi, type Plan } from "../plans/api";
import { SharedRisk } from "../plans/SharedRisk";
import { PLANS_KEY } from "../plans/planKeys";
import { PlanEditor } from "../plans/PlanEditor";
import { PlanCard } from "../plans/PlanCard";
import "../plans/plans.css";

export default function Plans() {
  const plans = useQuery({ queryKey: PLANS_KEY, queryFn: plansApi.list, retry: false });
  const guardCheck = useMutation({
    mutationFn: plansApi.checkArmedGuardrails,
    onSuccess: () => void plans.refetch(),
  });
  const [editing, setEditing] = useState<Plan | "new" | null>(null);
  const draftable = (plans.data?.items ?? []).filter((p) => !p.order_state || p.order_state.status === "not_submitted");
  return <div className="workspace-content plans-workspace">
    <header className="screen-heading"><h1>A plan before a trade.</h1><p>Save your entry, risk, and exits. Watching and preflight never send orders; placing requires a 0.4 s human hold and fresh paper-account guard checks.</p></header>
    <p id="hold-help" className="sr-only">Hold the mouse button, Space, or Enter for 400 milliseconds to confirm a risk-adding paper order. Releasing, losing focus, or changing the plan cancels the hold.</p>
    <div className="plan-actions" data-agent-hidden="">
      <Button onClick={() => setEditing("new")}>New plan</Button>
      <Button onClick={() => { setEditing(null); void plans.refetch(); }}>Reload plans</Button>
      <Button disabled={guardCheck.isPending} onClick={() => guardCheck.mutate()}>Check armed guardrails</Button>
    </div>
    {guardCheck.error && <p role="alert">{planError(guardCheck.error)}</p>}
    {guardCheck.data?.message && <p role="alert">{guardCheck.data.message}</p>}
    {plans.error && <p role="alert">{planError(plans.error)}</p>}
    {plans.isPending && <p>Loading saved plans…</p>}
    {editing && <PlanEditor key={editing === "new" ? "new" : `${editing.id}:${editing.revision}`} plan={editing === "new" ? undefined : editing} close={() => setEditing(null)} />}
    {draftable.length > 0 && <SharedRisk key={`risk:${draftable.map((plan) => `${plan.id}:${plan.revision}`).join(",")}`} plans={draftable} />}
    {[false, true].map((watching) => <section key={String(watching)} aria-label={watching ? "Plans you're watching" : "Draft plans"}>
      <h2>{watching ? "Plans you're watching" : "Draft plans"}</h2>
      <div className="plan-grid">{plans.data?.items.filter((plan) => !!plan.draft.watching === watching).map((plan) =>
        <PlanCard key={`${plan.id}:${plan.revision}`} plan={plan} edit={() => setEditing(plan)} />)}</div>
      {!plans.isPending && !plans.error && !plans.data?.items.some((plan) => !!plan.draft.watching === watching) && <p>No {watching ? "watched" : "draft"} plans yet.</p>}
    </section>)}
    <p>Paper account only. Watching checks prices only while Plans is open; no away notifications. Options are single-leg long entries with manual exits only.</p>
  </div>;
}
