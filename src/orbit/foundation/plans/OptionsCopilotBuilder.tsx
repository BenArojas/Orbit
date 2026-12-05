import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { Picker } from "../components/Picker";
import { planError, plansApi, type Plan } from "./api";
import { PLANS_KEY } from "./planKeys";
import { useOptionsCopilotProposal } from "./useOptionsCopilot";
import type { OptionChoiceCard, OptionIntentRequest, OptionIntentResponse } from "@/types/optionsCopilot";

const DIRECTIONS = [{
  items: [
    { value: "up", label: "Up" }, { value: "down", label: "Down" },
    { value: "breakout", label: "Breakout" }, { value: "bounce", label: "Bounce at level" },
  ],
}] as const;

const TIMEFRAMES = [{
  items: [
    { value: "today", label: "Today / Scalp" }, { value: "days", label: "Days / Swing" }, { value: "weeks", label: "Weeks" },
  ],
}] as const;

function ChoiceCard({ choice, saving, onStage }: { choice: OptionChoiceCard; saving: boolean; onStage: (c: OptionChoiceCard) => void }) {
  const { risk_card: rc, pro_details: pro } = choice;
  return <article className="foundation-card copilot-choice" data-tier={choice.tier}>
    <h3>{choice.label}</h3>
    <p><strong>{choice.strategy_summary}</strong></p>
    <p>{rc.headline}</p>
    <p>Contracts: {rc.contracts} · Cost/contract: ${rc.net_cost_per_contract} · Breakeven: ${rc.breakeven}</p>
    {rc.liquidity_warning && <p role="status">{rc.liquidity_warning}</p>}
    <details className="plan-disclosure">
      <summary>Pro details (Greeks &amp; IV)</summary>
      <p>
        DTE {pro.dte} · Delta {pro.delta?.toFixed(2) ?? "n/a"} · Gamma {pro.gamma?.toFixed(3) ?? "n/a"} ·
        Theta {pro.theta?.toFixed(2) ?? "n/a"} · Vega {pro.vega?.toFixed(2) ?? "n/a"} ·
        IV {pro.iv != null ? `${(pro.iv * 100).toFixed(1)}%` : "n/a"}
      </p>
    </details>
    <div className="plan-actions">
      <Button type="button" disabled={saving || rc.contracts === 0} onClick={() => onStage(choice)}>
        {saving ? "Staging…" : "Stage as draft plan"}
      </Button>
    </div>
  </article>;
}

function CopilotResults({ data, saving, onStage }: { data: OptionIntentResponse; saving: boolean; onStage: (c: OptionChoiceCard) => void }) {
  return <div className="copilot-results">
    <p>
      <strong>{data.underlying_symbol} ({data.underlying_sec_type})</strong>
      {data.spot_price != null && ` · Spot $${data.spot_price.toFixed(2)}`}
      {data.expected_move != null && ` · Expected move ±$${data.expected_move.toFixed(2)}`}
    </p>
    {data.smaller_underlying_hint && <p role="status">{data.smaller_underlying_hint}</p>}
    <div className="plan-grid">
      {data.choices.map((choice) => <ChoiceCard key={choice.tier} choice={choice} saving={saving} onStage={onStage} />)}
    </div>
  </div>;
}

function CopilotForm({ pending, onSubmit }: { pending: boolean; onSubmit: (req: OptionIntentRequest) => void }) {
  const [symbol, setSymbol] = useState("SPX");
  const [direction, setDirection] = useState<OptionIntentRequest["direction"]>("down");
  const [timeframe, setTimeframe] = useState<OptionIntentRequest["timeframe"]>("today");
  const [riskBudget, setRiskBudget] = useState("500");
  const [triggerLevel, setTriggerLevel] = useState("");
  const [targetLevel, setTargetLevel] = useState("");
  const [stopLevel, setStopLevel] = useState("");
  const handle = (event: React.FormEvent) => {
    event.preventDefault();
    onSubmit({
      symbol: symbol.trim().toUpperCase(), direction, timeframe, risk_budget: riskBudget,
      trigger_level: triggerLevel.trim() || null, target_level: targetLevel.trim() || null, stop_level: stopLevel.trim() || null,
    });
  };
  return <form onSubmit={handle} className="copilot-form">
    <div className="option-contract-fields">
      <label>Ticker (Stock or Index: SPX, XSP, NDX, RUT)
        <input aria-label="Copilot ticker" value={symbol} onChange={(e) => setSymbol(e.target.value)} />
      </label>
      <Picker label="Direction" accessibleLabel="Copilot direction" value={direction} groups={DIRECTIONS} onChange={setDirection} />
      <Picker label="Timeframe" accessibleLabel="Copilot timeframe" value={timeframe} groups={TIMEFRAMES} onChange={setTimeframe} />
      <label>Max dollar risk ($)<input aria-label="Copilot max risk" inputMode="decimal" value={riskBudget} onChange={(e) => setRiskBudget(e.target.value)} /></label>
    </div>
    <div className="option-contract-fields">
      <label>Trigger level (optional)<input inputMode="decimal" value={triggerLevel} onChange={(e) => setTriggerLevel(e.target.value)} /></label>
      <label>Target level (optional)<input inputMode="decimal" value={targetLevel} onChange={(e) => setTargetLevel(e.target.value)} /></label>
      <label>Stop alert level (optional)<input inputMode="decimal" value={stopLevel} onChange={(e) => setStopLevel(e.target.value)} /></label>
    </div>
    <div className="plan-actions">
      <Button type="submit" disabled={pending || !symbol.trim() || !riskBudget.trim()}>
        {pending ? "Inspecting levels & chain…" : "Propose 3 options"}
      </Button>
    </div>
  </form>;
}

export function OptionsCopilotBuilder({ onCreated, onClose }: { onCreated?: (plan: Plan) => void; onClose: () => void }) {
  const qc = useQueryClient();
  const propose = useOptionsCopilotProposal();
  const stage = useMutation({
    mutationFn: (choice: OptionChoiceCard) => plansApi.create(choice.suggested_draft),
    onSuccess: (created) => { void qc.invalidateQueries({ queryKey: PLANS_KEY }); onCreated?.(created); },
  });
  return <section className="foundation-card copilot-builder" data-agent-hidden="" aria-label="Options Copilot">
    <header className="option-editor-heading">
      <h2>Plain-English Options Copilot</h2>
      <Button type="button" onClick={onClose}>Close</Button>
    </header>
    <CopilotForm pending={propose.isPending} onSubmit={(req) => propose.mutate(req)} />
    {propose.error && <p role="alert">{planError(propose.error)}</p>}
    {stage.error && <p role="alert">{planError(stage.error)}</p>}
    {propose.data && <CopilotResults data={propose.data} saving={stage.isPending} onStage={(c) => stage.mutate(c)} />}
  </section>;
}
