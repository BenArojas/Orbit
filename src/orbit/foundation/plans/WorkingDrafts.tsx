import { useState, type CSSProperties } from "react";
import { Button } from "@ui-sdk/react/button";
import { ChevronRight } from "lucide-react";
import type { ChartPlanDraft, ChartPlanDraftFields } from "@/types/chartPlanDraft";
import { playbookNames } from "../ideas/api";
import { planError, type ExecutionStyle } from "./api";
import { validDraftPrice } from "./useChartPlanDraft";

const executionLabels: Record<ExecutionStyle, string> = {
  standard: "Standard limit",
  adaptive_normal: "Adaptive (Normal)",
  adaptive_urgent: "Adaptive (Urgent)",
  midprice: "MidPrice (Stocks)",
};

function savedAmount(value: string) {
  const amount = value.trim();
  if (!amount) return "Not set";
  if (!validDraftPrice(amount)) return amount;
  const [whole, decimals = ""] = amount.split(".");
  return `$${(whole || "0").replace(/\B(?=(\d{3})+(?!\d))/g, ",")}.${decimals.padEnd(2, "0")}`;
}

function savedLevels({ entry, stop, targets }: ChartPlanDraftFields) {
  const targetFields = (targets.length ? targets : [""]).map((value, index) => ({
    label: targets.length > 1 ? `Target ${index + 1}` : "Target",
    value,
    kind: "target",
  }));
  return [
    { label: "Entry limit", value: entry, kind: "entry" },
    { label: "Protective stop", value: stop, kind: "stop" },
    ...targetFields,
  ];
}

function priceMarkers(levels: ReturnType<typeof savedLevels>) {
  const prices = levels.map((level) => ({ ...level, price: Number(level.value) }));
  if (prices.some(({ value, price }) => !validDraftPrice(value) || !Number.isFinite(price) || price <= 0 || savedAmount(value).length > 13)) return null;
  prices.sort((left, right) => left.price - right.price);
  const low = prices[0].price;
  const range = prices[prices.length - 1].price - low;
  if (range <= 0) return null;
  const minimumGap = 0.23 * range;
  if (prices.some(({ price }, index) => index > 0 && price - prices[index - 1].price < minimumGap)) return null;
  return prices.map((level) => ({ ...level, position: (level.price - low) / range * 100 }));
}

function persistedPlanSettings({ riskBudget, executionStyle, playbook }: ChartPlanDraftFields) {
  return [
    { label: "Risk budget", value: savedAmount(riskBudget), amount: true },
    { label: "Execution style", value: executionLabels[executionStyle ?? "standard"] },
    { label: "Playbook", value: playbook ? playbookNames[playbook] : "No playbook" },
  ];
}

function DraftPriceTrack({ markers, settings }: {
  markers: NonNullable<ReturnType<typeof priceMarkers>>; settings: ReturnType<typeof persistedPlanSettings>;
}) {
  return <div className="working-draft-track-layout">
    <figure className="working-draft-price-track">
      <figcaption>Saved price levels</figcaption>
      <dl className="working-draft-price-axis">{markers.map(({ label, value, kind, position }) =>
        <div key={label} className="working-draft-price-marker" data-level={kind}
          style={{ "--saved-level-position": `${position}%` } as CSSProperties}>
          <dt>{label}</dt><dd>{savedAmount(value)}</dd>
        </div>)}
      </dl>
    </figure>
    <section className="working-draft-track-settings" aria-label="Saved plan settings">
      <h4>Saved plan settings</h4>
      <dl>{settings.map(({ label, value, amount }) => <div key={label} className={amount ? "working-draft-amount" : undefined}>
        <dt>{label}</dt><dd>{value}</dd>
      </div>)}</dl>
    </section>
  </div>;
}

function DiscardConfirmation({ symbol, pending, error, onCancel, onConfirm }: {
  symbol: string; pending: boolean; error: string | null; onCancel: () => void; onConfirm: () => void;
}) {
  return <div className="working-draft-confirm" role="group" aria-label={`Confirm discarding ${symbol} draft`}>
    <p>Discard the saved {symbol} working draft? This removes the saved draft only.</p>
    <div className="working-draft-actions">
      <Button type="button" className="working-draft-discard-confirm" disabled={pending} onClick={onConfirm}>
        {pending ? "Discarding…" : `Confirm discard ${symbol}`}
      </Button>
      <Button type="button" disabled={pending} onClick={onCancel}>Cancel</Button>
    </div>
    {error && <p role="alert">{error}</p>}
  </div>;
}

function DraftPreview({ draft, reopen, onDiscard, compact }: {
  draft: ChartPlanDraft; reopen: () => void; onDiscard?: () => Promise<void>; compact: boolean;
}) {
  const { symbol, direction, horizon } = draft.fields;
  const [confirming, setConfirming] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const levels = savedLevels(draft.fields);
  const settings = persistedPlanSettings(draft.fields);
  const markers = compact ? null : priceMarkers(levels);
  async function confirmDiscard() {
    if (!onDiscard) return;
    setPending(true);
    setError(null);
    try {
      await onDiscard();
    } catch (err) {
      setError(planError(err));
      setPending(false);
    }
  }
  return <article className="working-draft foundation-card" aria-label={`${symbol} working draft`}>
    <header className="working-draft-heading">
      <div><h3>{symbol}</h3><span>{direction === "short" ? "Short" : "Long"} · {horizon === "intraday" ? "Intraday" : "Swing"}</span></div>
      <div className="working-draft-actions">
        {onDiscard && !confirming && <Button type="button" className="working-draft-discard"
          onClick={() => { setError(null); setConfirming(true); }} aria-label={`Discard ${symbol} draft`}>
          Discard draft
        </Button>}
        <Button className="working-draft-reopen" onClick={reopen} disabled={pending} aria-label={`Reopen ${symbol} draft`}>
          Reopen draft <ChevronRight size={14} aria-hidden="true" />
        </Button>
      </div>
    </header>
    {confirming && <DiscardConfirmation symbol={symbol} pending={pending} error={error}
      onCancel={() => { setConfirming(false); setError(null); }} onConfirm={() => void confirmDiscard()} />}
    {markers ? <DraftPriceTrack markers={markers} settings={settings} /> : <dl className="working-draft-fields">
      {levels.map(({ label, value }) => <div key={label} className="working-draft-amount"><dt>{label}</dt><dd>{savedAmount(value)}</dd></div>)}
      {settings.map(({ label, value, amount }) => <div key={label} className={amount ? "working-draft-amount" : undefined}>
        <dt>{label}</dt><dd>{value}</dd>
      </div>)}
    </dl>}
  </article>;
}

export function WorkingDrafts({ drafts, reopen, onDiscard, compact = false }: {
  drafts: readonly ChartPlanDraft[]; reopen: (draft: ChartPlanDraft) => void;
  onDiscard?: (draft: ChartPlanDraft) => Promise<void>; compact?: boolean;
}) {
  if (!drafts.length) return null;
  return <section className="working-drafts" aria-label="Working drafts">
    <header><h2>Working drafts</h2><p>{drafts.length} {drafts.length === 1 ? "draft" : "drafts"}</p></header>
    {drafts.map((draft) => <DraftPreview key={`${draft.id}:${draft.revision}`} draft={draft}
      reopen={() => reopen(draft)} onDiscard={onDiscard ? () => onDiscard(draft) : undefined} compact={compact} />)}
  </section>;
}
