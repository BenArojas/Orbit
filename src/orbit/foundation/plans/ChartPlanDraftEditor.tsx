import { useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Button } from "@ui-sdk/react/button";
import { Plus, X } from "lucide-react";
import type { ChartPlanDraft, ChartPlanDraftFields, ChartPlanInstrument } from "@/types/chartPlanDraft";
import { playbookNames } from "../ideas/api";
import { useChartPlanDraft, validDraftPrice } from "./useChartPlanDraft";

function PriceField({ label, value, update, valid = true, action, autoFocus }: {
  label: string;
  value: string;
  update: (value: string) => void;
  valid?: boolean;
  action?: ReactNode;
  autoFocus?: boolean;
}) {
  const id = useId();
  const [visited, setVisited] = useState(false);
  const error = visited && !!value && (!validDraftPrice(value) || Number(value) <= 0 || !valid);
  return <div className="chart-draft-field" data-complete={visited && !!value && !error}>
    <div className="chart-draft-field-heading"><label htmlFor={id}>{label}</label>{action}</div>
    <input id={id} type="text" inputMode="decimal" maxLength={32} value={value} autoFocus={autoFocus}
      aria-invalid={error || undefined} onBlur={() => setVisited(true)} onChange={(event) => update(event.target.value)} />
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
      <label className="chart-draft-field"><span>Trade horizon</span>
        <select value={fields.horizon} onChange={(event) => update({ horizon: event.target.value as ChartPlanDraftFields["horizon"] })}>
          <option value="swing">Swing · can hold overnight</option><option value="intraday">Intraday · same session</option>
        </select>
      </label>
      <label className="chart-draft-field"><span>Playbook <small>Setup to track in Review</small></span>
        <select value={fields.playbook ?? ""} onChange={(event) => update({ playbook: (event.target.value || null) as ChartPlanDraftFields["playbook"] })}>
          <option value="">No playbook</option>
          {Object.entries(playbookNames).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
        </select>
      </label>
      <PriceField label="Breakout trigger" value={fields.trigger} update={(trigger) => update({ trigger })} />
      <label className="chart-draft-field"><span>Entry expiry <small>Local time</small></span>
        <input type="datetime-local" value={localDateTime(fields.entryExpiresAt)} onChange={(event) =>
          update({ entryExpiresAt: event.target.value ? new Date(event.target.value).toISOString() : null })} />
      </label>
    </div>
    <label className="chart-draft-watch"><input type="checkbox" checked={fields.watching}
      onChange={(event) => update({ watching: event.target.checked })} /> Watch price only</label>
  </details>;
}

function DraftTargets({ fields, update }: Parameters<typeof DraftOptions>[0]) {
  const [secondTarget, setSecondTarget] = useState(fields.targets.length > 1);
  const added = useRef(false);
  const targets = useRef<HTMLDivElement>(null);
  const entry = Number(fields.entry);
  const add = <Button type="button" className="chart-draft-target-action" aria-label="Add second target"
    onClick={() => { added.current = true; setSecondTarget(true); }}><Plus aria-hidden="true" size={14} /> Add</Button>;
  const remove = <Button type="button" className="chart-draft-target-action" aria-label="Remove second target"
    onClick={() => {
      update({ targets: fields.targets.slice(0, 1) });
      setSecondTarget(false);
      requestAnimationFrame(() => targets.current?.querySelector("button")?.focus());
    }}><X aria-hidden="true" size={14} /></Button>;

  return <div className="chart-draft-targets" ref={targets}>
    <PriceField label={secondTarget ? "Target 1 ($)" : "Target ($)"} value={fields.targets[0] ?? ""}
      valid={!entry || Number(fields.targets[0]) > entry} action={secondTarget ? undefined : add}
      update={(value) => update({ targets: setTarget(fields, 0, value) })} />
    {secondTarget && <PriceField label="Target 2 ($)" value={fields.targets[1] ?? ""}
      valid={Number(fields.targets[1]) > Math.max(entry, Number(fields.targets[0]) || 0)}
      action={remove} autoFocus={added.current}
      update={(value) => update({ targets: setTarget(fields, 1, value) })} />}
  </div>;
}

function DraftPrices({ fields, update }: Parameters<typeof DraftOptions>[0]) {
  const entry = Number(fields.entry);
  return <div className="chart-draft-fields">
    <PriceField label="Entry limit ($)" value={fields.entry} update={(value) => update({ entry: value })} />
    <PriceField label="Protective stop ($)" value={fields.stop}
      valid={!entry || Number(fields.stop) < entry} update={(stop) => update({ stop })} />
    <DraftTargets fields={fields} update={update} />
    <PriceField label="Risk budget ($)" value={fields.riskBudget} update={(riskBudget) => update({ riskBudget })} />
  </div>;
}

function DraftSizing({ sizing }: { sizing: ReturnType<typeof useChartPlanDraft>["sizing"] }) {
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

export function ChartPlanDraftEditor({ instrument, initialDraft, close }: {
  instrument: ChartPlanInstrument;
  initialDraft?: ChartPlanDraft;
  close: () => void;
}) {
  const { fields, update, save, sizing, reason } = useChartPlanDraft(instrument, initialDraft);
  const verified = save.data?.status === "verified";
  function submit(event: FormEvent) {
    event.preventDefault();
    if (!verified && !save.isPending) save.mutate();
  }

  return <form className="chart-draft-editor" aria-label="Draft a stock plan" onSubmit={submit} data-agent-hidden="">
    <header><h2>Draft a plan</h2><p>{instrument.symbol}{instrument.name ? ` · ${instrument.name}` : ""}</p></header>
    <fieldset disabled={save.isPending || verified}>
      <DraftPrices fields={fields} update={update} />
      <DraftSizing sizing={sizing} />
      <DraftOptions fields={fields} update={update} />
    </fieldset>
    {reason && <p role="status">{save.data?.status === "working" && <strong>Draft saved. </strong>}{reason}</p>}
    {save.error && <p role="alert">{save.error.message}</p>}
    {verified && <p role="status">Draft saved to Plans.</p>}
    <footer>
      <Button type="button" disabled={save.isPending} onClick={close}>Close</Button>
      <Button className="chart-draft-save" type="submit" disabled={save.isPending || verified}>
        {save.isPending ? "Saving…" : "Save draft"}
      </Button>
    </footer>
  </form>;
}
