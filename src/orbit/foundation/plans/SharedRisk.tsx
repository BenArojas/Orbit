import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { planError, plansApi, type Plan } from "./api";

export function SharedRisk({ plans }: { plans: Plan[] }) {
  const client = useQueryClient();
  const [selected, setSelected] = useState<string[]>([]);
  const [budget, setBudget] = useState("500");
  const [settled, setSettled] = useState(budget);
  const [review, setReview] = useState("");
  useEffect(() => { const timer = setTimeout(() => setSettled(budget), 300); return () => clearTimeout(timer); }, [budget]);
  const request = { plans: plans.filter((plan) => selected.includes(plan.id)).map((plan) => ({ plan_id: plan.id, revision: plan.revision })), risk_budget: settled };
  const signature = JSON.stringify(request);
  const preview = useQuery({ queryKey: ["shared-risk", request], queryFn: () => plansApi.riskPreview(request),
    enabled: request.plans.length > 0 && !!settled, retry: false });
  const accept = useMutation({ mutationFn: () => plansApi.acceptRisk(request),
    onSuccess: async () => { await client.invalidateQueries({ queryKey: ["plans"] }); setSelected([]); setReview(""); } });
  const current = budget === settled && preview.isSuccess && !preview.isFetching;
  const reset = () => { setReview(""); accept.reset(); };
  return <section className="foundation-card shared-risk" data-agent-hidden="" aria-label="Shared risk sizing">
    <h2>Compare plans at the same risk</h2>
    <p>Select up to three saved alternatives, such as Intraday, Swing, and Options. Each gets its own full risk budget, not a split budget. Nothing is sent to IBKR.</p>
    <fieldset disabled={accept.isPending}>
      <div className="plan-actions">{plans.map((plan) => <label key={plan.id}>
        <input type="checkbox" aria-label={`Size ${plan.draft.horizon} ${plan.draft.instrument} ${plan.draft.conid} together`}
          checked={selected.includes(plan.id)} disabled={!selected.includes(plan.id) && selected.length >= 3}
          onChange={(event) => { reset(); setSelected((ids) => event.target.checked ? [...ids, plan.id] : ids.filter((id) => id !== plan.id)); }} />
        {plan.draft.horizon} · {plan.draft.instrument} · {plan.draft.conid} · r{plan.revision}
      </label>)}</div>
      <label>Risk per alternative ($)<input aria-label="Shared risk budget" inputMode="decimal" value={budget}
        onChange={(event) => { reset(); setBudget(event.target.value); }} /></label>
      <input aria-label="Shared risk slider" type="range" min="25" max="1000" step="25" value={budget}
        onChange={(event) => { reset(); setBudget(event.target.value); }} />
      {preview.error && <p role="alert">{planError(preview.error)}</p>}
      {selected.length > 0 && !current && !preview.error && <p>Updating all selected sizes…</p>}
      {current && <div className="plan-grid">{preview.data.items.map((item) => <div key={item.plan.id} className="plan-sizing">
        <h3>{item.plan.draft.horizon} · {item.plan.draft.instrument} · {item.plan.draft.conid}</h3>
        <strong>{item.sizing.quantity} {item.draft.instrument === "option" ? "contracts" : "shares"}</strong>
        <span>Planned risk ${item.sizing.planned_risk}</span>
        <span>Budget ${item.plan.draft.risk_budget} → ${item.draft.risk_budget}</span>
        <p>{item.sizing.risk_description}</p>
      </div>)}</div>}
      {review === signature && current ? <div className="plan-review">
        <p>Accept all {selected.length} risk-budget revisions together. Entries, stops, targets, and watch state stay unchanged.</p>
        <Button onClick={() => accept.mutate()}>Accept risk revisions</Button>
      </div> : <Button disabled={!current || !selected.length} onClick={() => setReview(signature)}>Review risk changes</Button>}
    </fieldset>
    {accept.error && <p role="alert">{planError(accept.error)} Save was not confirmed. Reload the latest plans before retrying.</p>}
  </section>;
}
