import { useVisibleControls } from "../agent/useVisibleControls";
import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Button } from "@ui-sdk/react/button";
import { Plus, X } from "lucide-react";
import type { ChartPlanDraft, ChartPlanDraftFields, ChartPlanInstrument } from "@/types/chartPlanDraft";
import type { ChartPlanLevelDraft } from "@/types/chartPlanOverlay";
import { CatalystBadge } from "../components/CatalystBadge";
import { Picker } from "../components/Picker";
import { useFoundationPreferences } from "../preferences";
import { PlanCorrelationWarning } from "./PlanCorrelationWarning";
import type { ExecutionStyle, Plan } from "./api";
import { playbookNames } from "../ideas/api";
import { ExecutionStylePicker } from "./ExecutionStylePicker";
import { RiskPresetsBar } from "./RiskPresetsBar";
import { useWorkspaceReview } from "../agent/useAgentReviewWorkspace";
import { stockDraftFindings } from "./domain/draftReview";
import { useChartPlanDraft, validDraftPrice } from "./useChartPlanDraft";

function PriceField({ label, value, update, valid = true, action, autoFocus, evidence }: {
  label: string;
  value: string;
  update: (value: string) => void;
  valid?: boolean;
  action?: ReactNode;
  autoFocus?: boolean;
  evidence?: string;
}) {
  const id = useId();
  const [visited, setVisited] = useState(false);
  const error = visited && !!value && (!validDraftPrice(value) || Number(value) <= 0 || !valid);
  return <div className="chart-draft-field" data-complete={visited && !!value && !error}>
    <label htmlFor={id}>{label}</label>
    <div className="chart-draft-field-control">
      <input id={id} data-review-field={evidence} type="text" inputMode="decimal" maxLength={32} value={value} autoFocus={autoFocus}
        aria-invalid={error || undefined} onBlur={() => setVisited(true)} onChange={(event) => update(event.target.value)} />
      {action}
    </div>
  </div>;
}

function setTarget(fields: ChartPlanDraftFields, index: number, value: string) {
  return Array.from({ length: Math.max(1, index + 1, fields.targets.length) }, (_, position) =>
    position === index ? value : fields.targets[position] ?? "");
}

function localDateTime(value: string | null) {
  if (!value) return "";
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

function DraftOptions({ fields, update }: {
  fields: ChartPlanDraftFields;
  update: (change: Partial<ChartPlanDraftFields>) => void;
}) {
  return <details className="chart-draft-options">
    <summary>Plan options</summary>
    <div className="chart-draft-fields">
      <Picker label="Trade horizon" value={fields.horizon} onChange={(horizon) => update({ horizon })}
        groups={[{ items: [{ value: "swing", label: "Swing" }, { value: "intraday", label: "Intraday" }] }]} />
      <Picker label="Playbook" value={fields.playbook ?? ""} onChange={(playbook) => update({ playbook: playbook || null })}
        groups={[{ items: [{ value: "", label: "No playbook" }, ...Object.entries(playbookNames).map(([value, label]) =>
          ({ value: value as keyof typeof playbookNames, label }))] }]} />
      <PriceField evidence="trigger" label="Breakout trigger" value={fields.trigger} update={(trigger) => update({ trigger })} />
      <label className="chart-draft-field"><span>Entry expiry <small>Local time</small></span>
        <input type="datetime-local" value={localDateTime(fields.entryExpiresAt)} onChange={(event) =>
          update({ entryExpiresAt: event.target.value ? new Date(event.target.value).toISOString() : null })} />
      </label>
    </div>
    <label className="chart-draft-watch"><input type="checkbox" checked={fields.watching}
      onChange={(event) => update({ watching: event.target.checked })} /> Watch plan</label>
    {fields.watching && <p>Checks prices while Plans is open.</p>}
  </details>;
}

function DraftTargets({ fields, update }: Parameters<typeof DraftOptions>[0]) {
  const [secondTarget, setSecondTarget] = useState(fields.targets.length > 1);
  useVisibleControls(secondTarget ? "target1" : "targets", secondTarget && "target2");
  const added = useRef(false);
  const targets = useRef<HTMLDivElement>(null);
  const entry = Number(fields.entry);
  const add = <Button type="button" className="chart-draft-target-action" aria-label="Add second target"
    onClick={() => { added.current = true; setSecondTarget(true); }}><Plus aria-hidden="true" size={14} /> Add target</Button>;
  const remove = <Button type="button" className="chart-draft-target-action" aria-label="Remove second target"
    onClick={() => {
      update({ targets: fields.targets.slice(0, 1) });
      setSecondTarget(false);
      requestAnimationFrame(() => targets.current?.querySelector("button")?.focus());
    }}><X aria-hidden="true" size={14} /></Button>;

  const isShort = fields.direction === "short";
  const t1 = Number(fields.targets[0]);
  const t2 = Number(fields.targets[1]);
  const t1Valid = !entry || (isShort ? t1 < entry : t1 > entry);
  const t2Valid = isShort ? (t2 < Math.min(entry || Infinity, t1 || Infinity)) : (t2 > Math.max(entry, t1 || 0));
  return <div className="chart-draft-targets" ref={targets}>
    <PriceField evidence="targets" label={secondTarget ? "Target 1 ($)" : "Target ($)"} value={fields.targets[0] ?? ""}
      valid={t1Valid} action={secondTarget ? undefined : add}
      update={(value) => update({ targets: setTarget(fields, 0, value) })} />
    {secondTarget && <PriceField label="Target 2 ($)" value={fields.targets[1] ?? ""}
      valid={t2Valid} action={remove} autoFocus={added.current}
      update={(value) => update({ targets: setTarget(fields, 1, value) })} />}
  </div>;
}

function DraftPrices({ fields, update }: Parameters<typeof DraftOptions>[0]) {
  useVisibleControls("entryLimit", "protectiveStop", "riskBudget");
  const enableShort = useFoundationPreferences((s) => s.enableShortSelling);
  const direction = fields.direction ?? "long";
  const entry = Number(fields.entry);
  const stopValid = !entry || (direction === "short" ? Number(fields.stop) > entry : Number(fields.stop) < entry);
  return <div className="chart-draft-fields">
    {enableShort && (
      <Picker
        label="Direction"
        value={direction}
        onChange={(next) => update({ direction: next })}
        groups={[{ items: [{ value: "long", label: "Long (Buy)" }, { value: "short", label: "Short (Sell)" }] }]}
      />
    )}
    <PriceField evidence="entry" label="Entry limit ($)" value={fields.entry} update={(value) => update({ entry: value })} />
    <PriceField evidence="stop" label="Protective stop ($)" value={fields.stop} valid={stopValid} update={(stop) => update({ stop })} />
    <DraftTargets fields={fields} update={update} />
    <PriceField evidence="risk_budget" label="Risk budget ($)" value={fields.riskBudget} update={(riskBudget) => update({ riskBudget })} />
    <RiskPresetsBar onSelect={(riskBudget) => update({ riskBudget })} />
    <ExecutionStylePicker
      value={(fields.executionStyle ?? "standard") as ExecutionStyle}
      onChange={(executionStyle) => update({ executionStyle })}
    />
  </div>;
}

function DraftSizing({ sizing }: { sizing: ReturnType<typeof useChartPlanDraft>["sizing"] }) {
  useVisibleControls(!!sizing.size && "estimatedSize");
  return <div className="chart-draft-size" role="status" aria-label="Estimated position sizing">
    {sizing.size ? <>
      <div><span>Estimated size</span><strong>{sizing.size.quantity.toLocaleString()} shares</strong></div>
      <div><span>Planned price-to-stop risk</span><strong>${Number(sizing.size.planned_risk).toFixed(2)}</strong></div>
    </> : <>
      <p>{sizing.message}</p>
      {sizing.retry && <Button type="button" onClick={sizing.retry}>Retry sizing</Button>}
    </>}
  </div>;
}

function useDraftLevels(
  fields: ChartPlanDraftFields,
  update: (change: Partial<ChartPlanDraftFields>) => void,
  shares: number | null,
  onLevelsChange?: (levels: ChartPlanLevelDraft) => void,
) {
  const fieldsRef = useRef(fields);
  fieldsRef.current = fields;
  const targetsKey = fields.targets.join(",");
  useEffect(() => {
    if (!onLevelsChange) return;
    const toNum = (v: string) => { const n = Number(v); return Number.isFinite(n) && n > 0 ? n : null; };
    onLevelsChange({
      direction: fields.direction ?? "long",
      entry: toNum(fields.entry),
      stop: toNum(fields.stop),
      targets: targetsKey.split(",").map((t) => Number(t)).filter((n) => Number.isFinite(n) && n > 0),
      riskBudget: toNum(fields.riskBudget),
      shares,
      onChangeLevel: (kind, price, index = 0) => {
        const formatted = price.toFixed(2);
        if (kind === "entry") update({ entry: formatted });
        else if (kind === "stop") update({ stop: formatted });
        else update({ targets: setTarget(fieldsRef.current, index, formatted) });
      },
    });
  }, [fields.direction, fields.entry, fields.stop, targetsKey, fields.riskBudget, shares, onLevelsChange, update]);
}

function DraftBody({ fields, update, save, sizing, reason, conid }:
  ReturnType<typeof useChartPlanDraft> & { conid: number }) {
  const verified = save.data?.status === "verified";
  return <div className="chart-draft-body">
    <PlanCorrelationWarning conid={conid} />
    <fieldset disabled={save.isPending || verified}>
      <DraftPrices fields={fields} update={update} />
      <DraftSizing sizing={sizing} />
      <DraftOptions fields={fields} update={update} />
    </fieldset>
    {reason && <p role="status">{save.data?.status === "working" && <strong>Draft saved. </strong>}{reason}</p>}
    {save.error && <p role="alert">{save.error.message}</p>}
    {verified && <p role="status">Draft saved to Plans.</p>}
  </div>;
}

export function ChartPlanDraftEditor({ instrument, initialDraft, existingPlan, close, onSaved, onLevelsChange, paperOnly }: {
  instrument: ChartPlanInstrument;
  initialDraft?: ChartPlanDraft;
  existingPlan?: Plan;
  close: () => void;
  onSaved?: (plan: Plan) => void;
  onLevelsChange?: (levels: ChartPlanLevelDraft) => void;
  paperOnly?: boolean;
}) {
  const draft = useChartPlanDraft(instrument, initialDraft, existingPlan, onSaved, paperOnly);
  const { fields, update, save, sizing } = draft;
  const draftReview = useWorkspaceReview({
    label: `${instrument.symbol} · local-only draft feedback`,
    automatic: 20,
    evidenceKey: JSON.stringify(fields),
    findings: stockDraftFindings(fields, sizing.size),
  });
  const guided = fields.paperOnly === true || existingPlan?.draft.paper_only === true;
  useDraftLevels(fields, update, sizing.size?.quantity ?? null, onLevelsChange);
  const verified = save.data?.status === "verified";
  function submit(event: FormEvent) {
    event.preventDefault();
    if (verified || save.isPending) return;
    save.mutate(undefined, { onSuccess: (result) => {
      if (!existingPlan && result.status === "verified") onSaved?.(result.plan);
    } });
  }

  return <form id={draftReview.id} tabIndex={-1} className="chart-draft-editor" aria-label="Draft a stock plan" onSubmit={submit} data-agent-hidden="">
    <header>
      <h2>{existingPlan ? "Edit plan" : "Draft a plan"}</h2>
      <p>{instrument.symbol}{instrument.name ? ` · ${instrument.name}` : ""}</p>
      {guided && <p>IBKR Paper only</p>}
      <CatalystBadge conid={instrument.conid} symbol={instrument.symbol} />
    </header>
    <DraftBody {...draft} conid={instrument.conid} />
    <footer>
      <Button type="button" disabled={save.isPending} onClick={close}>Close</Button>
      {draftReview.open && <Button type="button" onClick={draftReview.open}>Review draft</Button>}
      <Button className="chart-draft-save" type="submit" disabled={save.isPending || verified}>
        {save.isPending ? "Saving…" : existingPlan ? "Save changes" : guided && onSaved ? "Save and review" : "Save draft"}
      </Button>
    </footer>
  </form>;
}
