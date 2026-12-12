import { useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { optionsApi } from "@/services/optionsApi";
import type {
  OptionComparisonLevels, OptionThesis, OptionTimingPreset as Preset, OptionThesisFormValues as FormValues, OptionThesisLevels as Levels,
} from "@/types/optionComparison";
import { plansApi, type Plan } from "../api";
import { formatUsd } from "../optionDisplay";
import { PLANS_KEY } from "../planKeys";

function exchangeDate(now: Date) {
  const parts = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", year: "numeric", month: "numeric", day: "numeric" })
    .formatToParts(now);
  const get = (name: string) => Number(parts.find((part) => part.type === name)?.value);
  return new Date(Date.UTC(get("year"), get("month") - 1, get("day"), 17));
}

function localTime(date: Date) {
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

function currentWeekEnd(now: Date) {
  const weekday = exchangeDate(now).getUTCDay();
  return String(weekday === 6 ? 6 : 5 - weekday);
}

function fastMoveTime(now: Date) {
  const day = exchangeDate(now);
  const weekday = day.getUTCDay();
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  }).formatToParts(now);
  const etMinute = Number(parts.find((p) => p.type === "hour")?.value) * 60 + Number(parts.find((p) => p.type === "minute")?.value);
  const limit = 15 * 60 + 55;
  if (weekday >= 1 && weekday <= 5 && etMinute < limit) {
    const suggested = Math.max(12 * 60, Math.min(limit, etMinute + 45));
    return localTime(new Date(now.getTime() + (suggested - etMinute) * 60_000));
  }
  if (weekday === 5) return "";
  day.setUTCDate(day.getUTCDate() + (weekday === 6 ? 2 : 1));
  return localTime(day);
}

function presetValues(preset: Exclude<Preset, "custom">, now = new Date()) {
  if (preset === "fast") return { moveAt: fastMoveTime(now), minDte: "0", maxDte: currentWeekEnd(now) };
  const day = exchangeDate(now);
  const days = { swing: 10, leaps: 90 }[preset];
  day.setUTCDate(day.getUTCDate() + days);
  if (day <= now) day.setUTCDate(day.getUTCDate() + 1);
  while (day.getUTCDay() === 0 || day.getUTCDay() === 6) day.setUTCDate(day.getUTCDate() + 1);
  const expiry = { swing: ["45", "60"], leaps: ["365", "730"] }[preset];
  return { moveAt: localTime(day), minDte: expiry[0], maxDte: expiry[1] };
}

function parseThesis(values: FormValues): OptionThesis | null {
  const symbol = values.symbol.trim().toUpperCase();
  const expected = new Date(values.moveAt);
  if (!/^[A-Z0-9.\-]{1,12}$/.test(symbol) || !Number.isFinite(expected.getTime()) || localTime(expected) !== values.moveAt) return null;
  const levels = [values.trigger, values.target, values.invalidation, values.maxDebit];
  if (!levels.every((value) => Number.isFinite(Number(value)) && Number(value) > 0)) return null;
  if (values.minDte.trim() === "" || values.maxDte.trim() === "") return null;
  const min = Number(values.minDte), max = Number(values.maxDte);
  if (!Number.isInteger(min) || !Number.isInteger(max) || min < 0 || min > max || max > 1095) return null;
  const [trigger, target, invalidation] = levels.map(Number);
  if (values.direction === "up" ? !(invalidation < trigger && trigger < target) : !(target < trigger && trigger < invalidation)) return null;
  return {
    symbol, direction: values.direction, trigger: values.trigger, target: values.target, invalidation: values.invalidation,
    max_debit: values.maxDebit, expected_move_at: expected.toISOString(), min_dte: min, max_dte: max,
  };
}

function savedPlanLevels(plan: Plan, levels: OptionComparisonLevels, direction: OptionThesis["direction"]): Levels | null {
  const draft = plan.draft;
  const anchor = draft.option_anchor;
  if (anchor?.underlying_conid === levels.underlying_conid && anchor.direction === direction && anchor.stop_price) {
    return { trigger: anchor.trigger_price, target: anchor.target_price, invalidation: anchor.stop_price };
  }
  if (draft.instrument !== "stock" || draft.conid !== levels.underlying_conid ||
      (draft.direction === "short" ? direction !== "down" : direction !== "up") ||
      !draft.trigger || !draft.targets[0] || !draft.stop) return null;
  return { trigger: draft.trigger, target: draft.targets[0], invalidation: draft.stop };
}

function chartLevels(data: OptionComparisonLevels, direction: OptionThesis["direction"]): Partial<Levels> {
  const { pdh, pdl, support, resistance } = data.levels;
  const trigger = direction === "up" ? pdh : pdl;
  const target = direction === "up" ? resistance : support;
  const invalidation = direction === "up" ? pdl : pdh;
  const result: Partial<Levels> = {};
  if (trigger != null) result.trigger = String(trigger);
  if (invalidation != null) result.invalidation = String(invalidation);
  if (target != null && trigger != null && (direction === "up" ? target > trigger : target < trigger)) {
    result.target = String(target);
  }
  return result;
}

function LoadLevels({ symbol, direction, onLoad }: {
  symbol: string;
  direction: OptionThesis["direction"];
  onLoad: (levels: Partial<Levels>) => void;
}) {
  const [open, setOpen] = useState(false);
  const enabled = open && /^[A-Z0-9.\-]{1,12}$/.test(symbol);
  const chart = useQuery({
    queryKey: ["option-comparison-levels", symbol], queryFn: ({ signal }) => optionsApi.comparisonLevels(symbol, signal), enabled,
  });
  const plans = useQuery({ queryKey: PLANS_KEY, queryFn: plansApi.list, enabled });
  const data = chart.data;
  const levels = data ? chartLevels(data, direction) : {};
  return <div className="option-compare-level-actions">
    <Button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>Load saved levels</Button>
    {open && <div className="option-compare-level-menu" aria-label="Level sources">
      <Button type="button" disabled={Object.keys(levels).length === 0} onClick={() => { onLoad(levels); setOpen(false); }}>
        Use chart levels
      </Button>
      {data && plans.data?.items.map((plan) => {
        const fromPlan = savedPlanLevels(plan, data, direction);
        return fromPlan && <Button type="button" key={plan.id} onClick={() => { onLoad(fromPlan); setOpen(false); }}>
          Use plan · {formatUsd(fromPlan.trigger)} → {formatUsd(fromPlan.target)}
        </Button>;
      })}
      {chart.isFetching || plans.isFetching ? <span role="status">Loading levels…</span>
        : <span>Review loaded levels and enter any missing target.</span>}
    </div>}
  </div>;
}

function PriceFields({ values, patch }: { values: FormValues; patch: (values: Partial<FormValues>) => void }) {
  const labels = { trigger: "Underlying trigger", target: "Underlying target", invalidation: "Invalidation", maxDebit: "Max debit" };
  return <div className="option-compare-inputs">
    {(["trigger", "target", "invalidation", "maxDebit"] as const).map((field) => <label key={field}>
      {labels[field]}
      <input type="number" step="any" min="0.0001" inputMode="decimal" required value={values[field]}
        onChange={(event) => patch({ [field]: event.target.value })} />
    </label>)}
  </div>;
}

function TimingFields({ values, patch, preset, onPreset }: {
  values: FormValues; patch: (values: Partial<FormValues>) => void; preset: Preset; onPreset: (preset: Preset) => void;
}) {
  return <div className="option-compare-timing">
    <label>Timing preset
      <select value={preset} onChange={(event) => onPreset(event.target.value as Preset)}>
        <option value="fast">Fast · Current week</option>
        <option value="swing">Swing · 45–60 DTE</option>
        <option value="leaps">LEAPS · 365–730 DTE</option>
        <option value="custom">Custom</option>
      </select>
    </label>
    <label>Expected move time (local)
      <input type="datetime-local" value={values.moveAt} required onChange={(event) => patch({ moveAt: event.target.value })} />
    </label>
    <label>Min DTE<input type="number" min="0" max="1095" required value={values.minDte}
      onChange={(event) => patch({ minDte: event.target.value })} /></label>
    <label>Max DTE<input type="number" min="0" max="1095" required value={values.maxDte}
      onChange={(event) => patch({ maxDte: event.target.value })} /></label>
  </div>;
}

export function OptionThesisForm({ busy, onChange, onSubmit, spot }: {
  busy: boolean;
  onChange: (thesis: OptionThesis | null) => void;
  onSubmit: (thesis: OptionThesis) => void;
  spot?: number | null;
}) {
  const [preset, setPreset] = useState<Preset>("fast");
  const [values, setValues] = useState<FormValues>(() => ({
    symbol: "SPX", direction: "down", trigger: "", target: "", invalidation: "", maxDebit: "500", ...presetValues("fast"),
  }));
  const [error, setError] = useState<string | null>(null);
  function patch(next: Partial<FormValues>) {
    const changed = { ...values, ...next };
    setValues(changed); onChange(parseThesis(changed));
    setError(null);
  }
  return <form className="option-compare-form" onSubmit={(event: FormEvent) => {
    event.preventDefault();
    const thesis = parseThesis(values);
    if (thesis && Date.parse(thesis.expected_move_at) > Date.now()) onSubmit(thesis);
    else setError("Check the price levels, future move time and expiration range.");
  }}>
    <div className="option-compare-top">
      <label>Symbol<input value={values.symbol} required maxLength={12}
        onChange={(event) => patch({ symbol: event.target.value.toUpperCase(), trigger: "", target: "", invalidation: "" })} /></label>
      <label>Thesis<select value={values.direction} onChange={(event) => patch({ direction: event.target.value as FormValues["direction"] })}>
        <option value="up">Bullish</option><option value="down">Bearish</option>
      </select></label>
      {spot != null && <strong>Spot {formatUsd(spot)}</strong>}
      <LoadLevels symbol={values.symbol.trim()} direction={values.direction} onLoad={patch} />
    </div>
    <PriceFields values={values} patch={patch} />
    <TimingFields values={values} preset={preset} onPreset={(next) => { setPreset(next); if (next !== "custom") patch(presetValues(next)); }}
      patch={(next) => { setPreset("custom"); patch(next); }} />
    {preset === "fast" && !values.moveAt && <p>Choose a custom move time and expiry window for the next session.</p>}
    <div className="option-compare-submit"><Button type="submit" disabled={busy}>{busy ? "Checking contracts…" : "Compare contracts"}</Button>
      {error && <span role="alert">{error}</span>}</div>
  </form>;
}
