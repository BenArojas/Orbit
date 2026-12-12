import { useState } from "react";
import { useOutletContext } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { ChevronDown, ChevronUp, SlidersHorizontal } from "lucide-react";
import type { AgentShellOutletContext } from "../agent/useAgentCoaching";
import { planError, plansApi, type Plan } from "./api";
import { CopilotChoiceCard } from "./CopilotChoiceCard";
import { CopilotLevelFields, CopilotMainFields } from "./CopilotFormFields";
import { buildCopilotAgentPrompt, formatOptionDate, formatUsd } from "./optionDisplay";
import { PLANS_KEY } from "./planKeys";
import { useOptionComparison, useOptionsCopilotProposal } from "./useOptionsCopilot";
import { OptionThesisForm } from "./components/OptionThesisForm";
import { ContractComparison, describeOptionContract } from "./components/ContractComparison";
import type { OptionComparisonResult, OptionThesis } from "@/types/optionComparison";
import type { OptionChoiceCard, OptionIntentRequest, OptionIntentResponse } from "@/types/optionsCopilot";

function requestSignature(req: OptionIntentRequest) {
  return [req.symbol, req.direction, req.timeframe, req.risk_budget, req.trigger_level ?? "", req.target_level ?? "", req.stop_level ?? ""].join("|");
}

function CopilotResults({ data, stale, saving, onStage, onAskAgent }: {
  data: OptionIntentResponse; stale: boolean; saving: boolean;
  onStage: (c: OptionChoiceCard) => void;
  onAskAgent?: (c: OptionChoiceCard) => void;
}) {
  const missingSpread = !data.choices.some((c) => c.tier === "steady");
  const metaParts = [
    data.spot_price != null ? `Spot ${formatUsd(data.spot_price)}` : null,
    data.expiration ? `Expiry ${formatOptionDate(data.expiration)} (${data.dte} DTE)` : null,
    data.expected_move != null ? `Expected move ±${formatUsd(data.expected_move)}` : null,
  ].filter(Boolean).join(" · ");

  return <div className="copilot-results" data-stale={stale || undefined}>
    <div className="copilot-summary-bar">
      <strong>{data.underlying_symbol} ({data.underlying_sec_type})</strong>
      <span className="copilot-summary-meta">{metaParts}</span>
    </div>
    {stale && <p className="copilot-stale-callout" role="status">
      Inputs changed since this scan. Click Propose 3 options to update these structures.
    </p>}
    {data.smaller_underlying_hint && <div className="copilot-hint-callout" role="status">{data.smaller_underlying_hint}</div>}
    {data.choices.length === 0 ? (
      <p className="copilot-note-inline" role="status">
        No option contracts could be priced for this expiry and direction. Check live option quotes or try another timeframe.
      </p>
    ) : <>
      {missingSpread && (
        <p className="copilot-note-inline" role="status">
          Debit spread omitted because two-sided live bid/ask quotes are needed to price both legs.
        </p>
      )}
      <div className="copilot-choices-grid" data-count={data.choices.length}>
        {data.choices.map((choice) => <CopilotChoiceCard key={choice.tier} choice={choice} saving={saving} stale={stale}
          onStage={onStage} onAskAgent={onAskAgent} />)}
      </div>
    </>}
  </div>;
}

function CopilotForm({ pending, onSubmit, onDraftChange }: {
  pending: boolean;
  onSubmit: (req: OptionIntentRequest) => void;
  onDraftChange: (sig: string) => void;
}) {
  const [symbol, setSymbol] = useState("SPX");
  const [direction, setDirection] = useState<OptionIntentRequest["direction"]>("down");
  const [timeframe, setTimeframe] = useState<OptionIntentRequest["timeframe"]>("today");
  const [riskBudget, setRiskBudget] = useState("500");
  const [showLevels, setShowLevels] = useState(false);
  const [triggerLevel, setTriggerLevel] = useState("");
  const [targetLevel, setTargetLevel] = useState("");
  const [stopLevel, setStopLevel] = useState("");

  const buildReq = (patch?: Partial<OptionIntentRequest>, includeLevels = showLevels): OptionIntentRequest => ({
    symbol: (patch?.symbol ?? symbol).trim().toUpperCase(),
    direction: patch?.direction ?? direction,
    timeframe: patch?.timeframe ?? timeframe,
    risk_budget: patch?.risk_budget ?? riskBudget,
    trigger_level: includeLevels ? ((patch?.trigger_level !== undefined ? patch.trigger_level : triggerLevel)?.trim() || null) : null,
    target_level: includeLevels ? ((patch?.target_level !== undefined ? patch.target_level : targetLevel)?.trim() || null) : null,
    stop_level: includeLevels ? ((patch?.stop_level !== undefined ? patch.stop_level : stopLevel)?.trim() || null) : null,
  });

  const handle = (event: React.FormEvent) => {
    event.preventDefault();
    onSubmit(buildReq());
  };

  function toggleLevels() {
    const next = !showLevels;
    setShowLevels(next);
    onDraftChange(requestSignature(buildReq(undefined, next)));
  }

  return <form onSubmit={handle} className="copilot-form">
    <CopilotMainFields symbol={symbol} direction={direction} timeframe={timeframe} riskBudget={riskBudget}
      onSymbol={(v) => {
        setSymbol(v);
        setTriggerLevel(""); setTargetLevel(""); setStopLevel("");
        onDraftChange(requestSignature(buildReq({ symbol: v, trigger_level: null, target_level: null, stop_level: null })));
      }}
      onDirection={(v) => { setDirection(v); onDraftChange(requestSignature(buildReq({ direction: v }))); }}
      onTimeframe={(v) => { setTimeframe(v); onDraftChange(requestSignature(buildReq({ timeframe: v }))); }}
      onRiskBudget={(v) => { setRiskBudget(v); onDraftChange(requestSignature(buildReq({ risk_budget: v }))); }} />
    {showLevels && <CopilotLevelFields triggerLevel={triggerLevel} targetLevel={targetLevel} stopLevel={stopLevel}
      onTrigger={(v) => { setTriggerLevel(v); onDraftChange(requestSignature(buildReq({ trigger_level: v }, true))); }}
      onTarget={(v) => { setTargetLevel(v); onDraftChange(requestSignature(buildReq({ target_level: v }, true))); }}
      onStop={(v) => { setStopLevel(v); onDraftChange(requestSignature(buildReq({ stop_level: v }, true))); }} />}
    <div className="copilot-actions">
      <button type="button" className="copilot-levels-toggle" aria-expanded={showLevels} onClick={toggleLevels}>
        <span>{showLevels ? "Hide custom price levels" : "Custom price levels (optional)"}</span>
        {showLevels ? <ChevronUp size={14} aria-hidden="true" /> : <ChevronDown size={14} aria-hidden="true" />}
      </button>
      <Button type="submit" className="plans-new" disabled={pending || !symbol.trim() || !riskBudget.trim()}>
        {pending ? "Inspecting levels & chain…" : "Propose 3 options"}
      </Button>
    </div>
  </form>;
}

function QuickOptionProposal({ onCreated }: { onCreated?: (plan: Plan) => void }) {
  const qc = useQueryClient();
  const { openAgentPrompt } = useOutletContext<AgentShellOutletContext | undefined>() ?? {};
  const propose = useOptionsCopilotProposal();
  const [submittedSig, setSubmittedSig] = useState<string | null>(null);
  const [currentSig, setCurrentSig] = useState<string | null>(null);
  const stage = useMutation({
    mutationFn: (choice: OptionChoiceCard) => plansApi.create(choice.suggested_draft),
    onSuccess: (created) => { void qc.invalidateQueries({ queryKey: PLANS_KEY }); onCreated?.(created); },
  });
  const stale = !!propose.data && submittedSig !== null && currentSig !== null && submittedSig !== currentSig;

  return <>
    <CopilotForm pending={propose.isPending} onDraftChange={setCurrentSig}
      onSubmit={(req) => { const sig = requestSignature(req); setSubmittedSig(sig); setCurrentSig(sig); propose.mutate(req); }} />
    {propose.error && <p role="alert">{planError(propose.error)}</p>}
    {stage.error && <p role="alert">{planError(stage.error)}</p>}
    {propose.data && <CopilotResults data={propose.data} stale={stale} saving={stage.isPending}
      onStage={(choice) => stage.mutate(choice)}
      onAskAgent={openAgentPrompt ? (choice) => openAgentPrompt(buildCopilotAgentPrompt(propose.data!, choice), {
        replace: true, ticker: propose.data!.underlying_symbol,
      }) : undefined} />}
  </>;
}

function ReviewOptionDraft({ result, notice, busy, onStage, onCancel }: {
  result: OptionComparisonResult; notice: string | null; busy: boolean; onStage: () => void; onCancel: () => void;
}) {
  const contract = result.contracts[0];
  return <section className="option-compare-review" aria-label="Review editable option draft">
    <div><h3>Review editable draft</h3>
      <p><strong>{result.symbol} {describeOptionContract(contract)}</strong> · {formatOptionDate(contract.candidate.long.expiry)} expiry</p>
      <p>{formatUsd(contract.cost)} per unit · {contract.reward_risk.toFixed(2)}× modeled reward / risk</p>
      <p>Orbit rechecks the debit before saving. You can edit the plan from Plans.</p>
      {notice && <p role="status">{notice}</p>}
    </div>
    <div><Button type="button" disabled={busy} onClick={onStage}>Recheck and stage draft</Button>
      <Button type="button" disabled={busy} onClick={onCancel}>Cancel review</Button></div>
  </section>;
}

function ComparedThesis({ thesis, spot, onEdit }: { thesis: OptionThesis; spot: number | null; onEdit: () => void }) {
  return <section className="option-compare-summary" aria-label="Compared thesis">
    <div><strong>{thesis.symbol}</strong> {thesis.direction === "up" ? "Bullish" : "Bearish"}
      {spot != null && <span> · Spot {formatUsd(spot)}</span>}
    </div>
    <Button type="button" onClick={onEdit}>Edit inputs</Button>
    <dl>{[{ label: "Trigger", value: formatUsd(thesis.trigger) }, { label: "Target", value: formatUsd(thesis.target) },
      { label: "Invalidation", value: formatUsd(thesis.invalidation) }, { label: "Max debit", value: formatUsd(thesis.max_debit) },
      { label: "Expiry range", value: `${thesis.min_dte}–${thesis.max_dte} DTE` }].map(({ label, value }) =>
      <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
  </section>;
}

function GuidedOptionComparison({ onCreated }: { onCreated?: (plan: Plan) => void }) {
  const flow = useOptionComparison(onCreated);
  const [editing, setEditing] = useState(false);
  const { compare, selection, changed } = flow;
  const scan = compare.data;
  const checked = selection.view;
  const busy = compare.isPending || selection.review.isPending || selection.stage.isPending;
  const error = compare.error ?? selection.review.error ?? selection.stage.error;
  const collapsed = !!scan?.result.contracts.length && !editing && !changed && !compare.isPending;
  return <div className="option-compare">
    {collapsed && <ComparedThesis thesis={scan.request.thesis} spot={scan.result.underlying_price}
      onEdit={() => { setEditing(true); flow.update(null); }} />}
    <div hidden={collapsed}>
      <OptionThesisForm busy={busy} onChange={flow.update} spot={changed ? null : scan?.result.underlying_price}
        onSubmit={(thesis) => { setEditing(false); flow.submit(thesis); }} />
    </div>
    {error && <p role="alert">{planError(error)}</p>}
    {checked && !changed && <ReviewOptionDraft result={checked.result} notice={selection.notice} busy={busy}
      onStage={() => selection.stage.mutate(checked)} onCancel={() => selection.setView(null)} />}
    {scan && <ContractComparison key={scan.result.checked_at} result={scan.result} thesis={scan.request.thesis}
      changed={changed || editing} busy={busy} onReview={flow.review} />}
  </div>;
}

export function OptionsCopilotBuilder({ onCreated, onClose }: { onCreated?: (plan: Plan) => void; onClose: () => void }) {
  const [quick, setQuick] = useState(false);
  return <section className="foundation-card copilot-builder" data-agent-hidden="" aria-label="Options Copilot">
    <header className="copilot-header">
      <div className="copilot-title-group">
        <span className="plan-type-icon option"><SlidersHorizontal aria-hidden="true" size={18} /></span>
        <h2>{quick ? "Quick options proposal" : "Compare option contracts"}</h2>
      </div>
      <div className="option-compare-header-actions">
        <Button type="button" onClick={() => setQuick(!quick)}>{quick ? "Back to comparison" : "Quick proposal"}</Button>
        <Button type="button" onClick={onClose}>Close</Button>
      </div>
    </header>
    {quick ? <QuickOptionProposal onCreated={onCreated} /> : <GuidedOptionComparison onCreated={onCreated} />}
  </section>;
}
