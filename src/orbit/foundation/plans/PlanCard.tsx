import { Button } from "@ui-sdk/react/button";
import { markSubmitAuthorized } from "@/lib/latencyMarks";
import { playbookNames } from "../ideas/api";
import { blockNames, planError, plansApi, type Plan } from "./api";
import { OrderStatus } from "./OrderStatus";
import { WatchPrice } from "./WatchPrice";
import { useWorkspaceReview } from "../agent/useAgentReviewWorkspace";
import { RiskAddingButton } from "../safety";
import { Sizing } from "./Sizing";
import { usePlanSubmission } from "./usePlanSubmission";

function PlanSummaryLines({ plan }: { plan: Plan }) {
  const { draft } = plan;
  const kindLabel = draft.instrument === "option_spread" ? "Vertical Spread" : draft.instrument === "option" ? "Option" : "Stock";
  return <>
    <h3 data-review-field="horizon" tabIndex={-1}>{draft.horizon === "intraday" ? "Intraday" : "Swing"} · {kindLabel} · contract {draft.conid}</h3>
    <p>Revision {plan.revision} · {draft.playbook ? playbookNames[draft.playbook] : "No playbook"}</p>
    <p><span data-review-field="risk_budget" tabIndex={-1}>Budget ${draft.risk_budget}</span> ·
      <span data-review-field="entry" tabIndex={-1}> limit ${draft.entry}</span>
      {draft.trigger && <span data-review-field="trigger" tabIndex={-1}> · trigger ${draft.trigger}</span>}</p>
    {draft.instrument === "stock" ? <p><span data-review-field="stop" tabIndex={-1}>Stop ${draft.stop}</span> ·
      <span data-review-field="targets" tabIndex={-1}> targets {draft.targets.map((t) => `$${t}`).join(" / ")}</span></p>
      : draft.instrument === "option_spread" && draft.spread
        ? <p data-review-field="option_anchor" tabIndex={-1}>{draft.spread.underlying_symbol} {draft.spread.expiry} ${draft.spread.long_strike}/${draft.spread.short_strike} {draft.spread.spread_type === "bull_call" ? "Bull Call" : "Bear Put"} · Defined-risk BAG debit spread.</p>
        : <p data-review-field="option_anchor" tabIndex={-1}>Full premium at risk. Manual exit only; no bracket, automatic stop, or automatic target.</p>}
  </>;
}

export function PlanCard({ plan, edit, allowAgentEdit = false }: { plan: Plan; edit: (riskBudget?: string) => void; allowAgentEdit?: boolean }) {
  const { liveState, setLiveState, preview, submit, watch } = usePlanSubmission(plan);
  const orderState = liveState ?? plan.order_state;
  const hasSubmitted = !!orderState && orderState.status !== "not_submitted";
  const savedReview = useWorkspaceReview({
    label: `${plan.draft.spread?.underlying_symbol ?? `Contract ${plan.draft.conid}`} · saved plan revision ${plan.revision}`,
    selection: { kind: "plan", plan_id: plan.id, revision: plan.revision },
  }, allowAgentEdit && !hasSubmitted && !submit.isPending ? { editPlan: edit } : undefined);
  const { draft } = plan;
  const actionLabel = draft.paper_only ? "Submit paper order" : draft.instrument === "option_spread"
    ? "Place vertical spread"
    : draft.instrument === "option" ? "Place long option" : draft.trigger ? "Arm breakout" : "Place stock plan";
  const holdRevision = `${plan.id}:${plan.revision}:${preview.data?.checked_at ?? ""}:${preview.data?.quote.received_at ?? ""}`;

  return <article id={savedReview.id} tabIndex={-1} className="foundation-card plan-card" data-agent-hidden="">
    <PlanSummaryLines plan={plan} />
    <div className="plan-actions">
      <Button disabled={hasSubmitted} onClick={() => edit()}>Edit plan</Button>
      <Button disabled={watch.isPending || hasSubmitted} onClick={() => watch.mutate()}>{draft.watching ? "Stop watching" : "Watch it"}</Button>
      <Button disabled={preview.isPending || hasSubmitted} onClick={() => preview.mutate()}>Check preflight</Button>
      {savedReview.open && <Button type="button" onClick={savedReview.open}>Devil's Advocate</Button>}
    </div>
    {watch.error && <p role="alert">{planError(watch.error)}</p>}
    {draft.watching && !hasSubmitted && (
      <WatchPrice plan={plan} preview={preview.data} holdRevision={holdRevision} armPending={submit.isPending} onArm={() => submit.mutate()} />
    )}
    {preview.error && <p role="alert">{planError(preview.error)}</p>}
    {preview.data && !hasSubmitted && <PreflightConsole plan={plan} preview={preview} submit={submit} actionLabel={actionLabel} holdRevision={holdRevision} />}
    {!preview.data && !hasSubmitted && <div className="plan-actions"><Button disabled>Check preflight before placing</Button></div>}
    {orderState && <OrderStatus plan={plan} state={orderState} onUpdate={setLiveState} />}
  </article>;
}


function PreflightConsole({ plan, preview, submit, actionLabel, holdRevision }: { plan: Plan; preview: ReturnType<typeof usePlanSubmission>["preview"]; submit: ReturnType<typeof usePlanSubmission>["submit"]; actionLabel: string; holdRevision: string }) {
  const { draft } = plan;
  if (!preview.data) return null;
  return <section aria-label="Preflight console" className="plan-console">
      <h3>Preflight snapshot</h3>
      <Sizing size={preview.data.sizing} />
      {preview.data.shortability && (
        <p className="shortability-preview">
          Short locate check (tick 236): <strong>{preview.data.shortability.status.replace(/_/g, " ")}</strong> · {preview.data.shortability.message}
        </p>
      )}
      {preview.data.what_if?.status === "available" && (
        <p className="whatif-preview">
          Broker whatIf preview · Margin change: {preview.data.what_if.init_margin_change ?? "n/a"} ·
          Est. commission: {preview.data.what_if.commission ?? "n/a"} {preview.data.what_if.commission_currency ?? ""}
        </p>
      )}
      <p>{preview.data.market_data_type === "delayed" ? "Delayed" : preview.data.market_data_type} data · {preview.data.quote.freshness} when checked · {preview.data.quote.received_at ?? "timestamp unavailable"}</p>
      {preview.data.blocks.length
        ? <ul>{preview.data.blocks.map((block) => <li key={block}>{blockNames[block] ?? block}</li>)}</ul>
        : <p>Preflight checks passed. Hold 0.4 s to submit revision {plan.revision} to your paper account; guards re-check at send time.</p>}
      {!!preview.data.warnings?.length && (
        <ul role="status" aria-label="Preflight warnings">
          {preview.data.warnings.map((w) => <li key={w}>Warning: {blockNames[w] ?? w}</li>)}
        </ul>
      )}
      <details><summary>{draft.instrument === "option" ? "Single-leg long option order" : "Parent-linked stock order graph"}</summary><ul>{preview.data.legs.map((leg) =>
        <li key={leg.role}>{leg.role}: {leg.quantity} · {leg.order_type} · {leg.tif}{leg.time_condition && ` · ${leg.time_condition}`}</li>)}</ul></details>
      <div className="plan-actions">
        {preview.data.eligible && !submit.isPending
          ? <RiskAddingButton
            label={actionLabel}
            revision={holdRevision}
            onHoldStart={() => { void plansApi.prewarm(plan).catch(() => undefined); }}
            onAction={() => {
              markSubmitAuthorized(plan.id);
              submit.mutate();
            }}
          />
          : <Button disabled>{submit.isPending ? "Submitting…" : "Blocked by guardrails"}</Button>}
      </div>
      {submit.error && <p role="alert">{planError(submit.error)}</p>}
    </section>;
}
