import { useState } from "react";
import { Button } from "@ui-sdk/react/button";
import { ChevronDown, ChevronUp, MessageSquare } from "lucide-react";
import { useFoundationPreferences } from "../preferences";
import { formatStrategySummary, formatUsd } from "./optionDisplay";
import type { OptionChoiceCard } from "@/types/optionsCopilot";

function liquidityBadge(status: OptionChoiceCard["risk_card"]["liquidity_status"]): { label: string; tone: "up" | "warn" | "muted" } {
  if (status === "liquid") return { label: "Liquid", tone: "up" };
  if (status === "wide_spread") return { label: "Wide spread", tone: "warn" };
  if (status === "thin") return { label: "Thin", tone: "warn" };
  return { label: "Quote unavailable", tone: "warn" };
}

function GreeksPanel({ pro }: { pro: OptionChoiceCard["pro_details"] }) {
  const hasAny = [pro.delta, pro.gamma, pro.theta, pro.vega, pro.iv].some((v) => v != null);
  if (!hasAny) {
    return <p className="copilot-greeks-empty">Days left: {pro.dte} · Greeks and IV unavailable without live option quotes.</p>;
  }
  return <dl className="copilot-greeks-grid">
    <div><dt>DTE</dt><dd>{pro.dte}</dd></div>
    <div><dt>Delta</dt><dd>{pro.delta != null ? pro.delta.toFixed(2) : "—"}</dd></div>
    <div><dt>Gamma</dt><dd>{pro.gamma != null ? pro.gamma.toFixed(3) : "—"}</dd></div>
    <div><dt>Theta</dt><dd>{pro.theta != null ? pro.theta.toFixed(2) : "—"}</dd></div>
    <div><dt>Vega</dt><dd>{pro.vega != null ? pro.vega.toFixed(2) : "—"}</dd></div>
    <div><dt>IV</dt><dd>{pro.iv != null ? `${(pro.iv * 100).toFixed(1)}%` : "—"}</dd></div>
  </dl>;
}

export function CopilotChoiceCard({ choice, saving, stale = false, onStage, onAskAgent }: {
  choice: OptionChoiceCard; saving: boolean; stale?: boolean;
  onStage: (c: OptionChoiceCard) => void;
  onAskAgent?: (c: OptionChoiceCard) => void;
}) {
  const { showRawGreeks, proDetails } = useFoundationPreferences();
  const [showGreeks, setShowGreeks] = useState(showRawGreeks || proDetails);
  const { risk_card: rc, pro_details: pro } = choice;
  const badge = liquidityBadge(rc.liquidity_status);
  const unquoted = rc.liquidity_status === "unavailable";
  const stageDisabled = saving || stale || rc.contracts === 0 || unquoted;

  return <article className="foundation-card copilot-choice" data-tier={choice.tier}>
    <header className="copilot-choice-head">
      <h3>{choice.label}</h3>
      <span className="copilot-liq-pill" data-tone={badge.tone}>{badge.label}</span>
    </header>
    <p className="copilot-choice-contract">{formatStrategySummary(choice.strategy_summary)}</p>
    <p className="copilot-choice-headline">{rc.headline}</p>
    <dl className="copilot-metrics">
      <div><dt>Contracts</dt><dd>{unquoted ? "—" : rc.contracts}</dd></div>
      <div><dt>Cost / contract</dt><dd>{unquoted && Number(rc.net_cost_per_contract) <= 0 ? "—" : formatUsd(rc.net_cost_per_contract)}</dd></div>
      <div><dt>Breakeven</dt><dd>{unquoted && rc.contracts === 0 ? "—" : formatUsd(rc.breakeven)}</dd></div>
    </dl>
    <div className="copilot-warn-slot">
      {rc.liquidity_warning && !unquoted ? <p className="copilot-choice-warn" role="status">{rc.liquidity_warning}</p> : null}
    </div>
    <div className="copilot-card-bottom">
      <div className="copilot-greeks-section">
        <button type="button" className="copilot-greeks-toggle" aria-expanded={showGreeks} onClick={() => setShowGreeks((v) => !v)}>
          <span>{showGreeks ? "Hide pro details (Greeks & IV)" : "Pro details (Greeks & IV)"}</span>
          {showGreeks ? <ChevronUp size={14} aria-hidden="true" /> : <ChevronDown size={14} aria-hidden="true" />}
        </button>
        {showGreeks && <GreeksPanel pro={pro} />}
      </div>
      <footer className="copilot-choice-footer">
        {onAskAgent && <Button type="button" onClick={() => onAskAgent(choice)}>
          <MessageSquare size={14} aria-hidden="true" /> Ask Agent
        </Button>}
        <Button type="button" className="plans-new" disabled={stageDisabled} onClick={() => onStage(choice)}>
          {saving ? "Staging…" : "Stage as draft plan"}
        </Button>
      </footer>
    </div>
  </article>;
}
