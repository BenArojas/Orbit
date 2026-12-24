import { useEffect, useState } from "react";
import { Button } from "@ui-sdk/react/button";
import { LineChart, MessageSquare } from "lucide-react";
import type { SetupScanOutcome, SetupScanRow } from "@/types/ideaSetup";
import { CatalystBadge } from "../components/CatalystBadge";
import { Picker } from "../components/Picker";
import { playbookNames, type Candidate, type PlaybookId, type Posture, type Rule } from "./api";
import {
  athCoverageSummary,
  defaultSetupPlaybook,
  formatSetupRule,
  setupAgentEvidence,
  setupOutcomeLabel,
  setupPlaybookOutcome,
} from "./setupInspectorModel";
import { setupEvidence, setupPlaybookOrder } from "./setupResults";

type OpenCandidate = (name: Candidate, compare?: boolean) => void;
type AskAboutSetup = (candidate: Candidate, evidence?: string) => void;

export function outcomeTone(outcome: SetupScanOutcome): "up" | "warn" | "muted" | "off" {
  if (outcome === "matched") return "up";
  if (outcome === "near" || outcome === "needs-data") return "warn";
  if (outcome === "off") return "off";
  return "muted";
}

function ruleResult(rule: Rule, off: boolean): { label: string; tone: "up" | "down" | "warn" | "off" } {
  if (off) return { label: "Off", tone: "off" };
  if (rule.pass === true) return { label: "Pass", tone: "up" };
  if (rule.pass === false) return { label: "Fail", tone: "down" };
  return { label: "Unavailable", tone: "warn" };
}

function SetupRulesTable({ rules, off }: { rules: readonly Rule[]; off: boolean }) {
  if (!rules.length) return <p className="setup-inspector-note">No rule checks are available for this playbook yet.</p>;
  return <div className="setup-rules-wrap">
    <table className="setup-rules-table">
      <thead><tr><th scope="col">Rule</th><th scope="col" className="setup-num">Observed</th><th scope="col">Required</th><th scope="col" className="setup-result-col">Result</th></tr></thead>
      <tbody>{rules.map((rule) => {
        const formatted = formatSetupRule(rule);
        const status = ruleResult(rule, off);
        return <tr key={rule.rule}>
          <th scope="row">{formatted.label}</th>
          <td className={formatted.prose ? "setup-prose" : "setup-num"}>{formatted.observed}</td>
          <td>{formatted.required}</td>
          <td className="setup-result-col"><span className="setup-pill" data-tone={status.tone}>{status.label}</span></td>
        </tr>;
      })}</tbody>
    </table>
  </div>;
}

function SetupPriceHistory({ row }: { row: SetupScanRow }) {
  if (!row.analysis) {
    return <p className="setup-inspector-note" role="status">{row.issue ?? "Price history unavailable for this ticker."}</p>;
  }
  const { daily, weekly, ath } = row.analysis.coverage;
  const athSummary = athCoverageSummary(ath);
  return <div className="setup-history-strip">
    <span>Price history</span>
    <strong>{daily} daily bars</strong>
    <strong>{weekly} weekly bars</strong>
    <strong className={athSummary.warn ? "setup-history-warn" : undefined}>{athSummary.label}</strong>
  </div>;
}

export function SetupDetailsPane({ row, active, posture, open, onAskAboutSetup, selectedPlaybook, onPlaybookChange, onReview }: {
  row: SetupScanRow;
  active: readonly PlaybookId[];
  posture?: Posture | null;
  open: OpenCandidate;
  onAskAboutSetup?: AskAboutSetup;
  selectedPlaybook?: PlaybookId | null;
  onPlaybookChange?: (id: PlaybookId) => void;
  onReview?: () => void;
}) {
  const [choice, setChosen] = useState<PlaybookId>(() => defaultSetupPlaybook(row, active));
  const chosen = selectedPlaybook ?? choice;
  useEffect(() => { setChosen(defaultSetupPlaybook(row, active)); }, [row.candidate.conid, row.match?.id, row.near?.evaluation.id]);
  const enabled = active.includes(chosen);
  const evaluation = row.analysis?.playbooks.find((item) => item.id === chosen);
  const outcome = setupPlaybookOutcome(evaluation, enabled);
  const groups = [{ items: setupPlaybookOrder.map((id) => ({ value: id, label: playbookNames[id] })) }];
  const matchedReason = evaluation?.match === true ? setupEvidence(evaluation).reason : null;
  const handleAsk = onAskAboutSetup
    ? () => onAskAboutSetup(row.candidate, setupAgentEvidence(row, chosen, outcome, posture))
    : onReview;
  return <article className="setup-inspector" aria-label={row.candidate.symbol}>
    <header className="setup-inspector-header">
      <div className="setup-inspector-title">
        <h3>{row.candidate.symbol}</h3>
        <CatalystBadge conid={row.candidate.conid} symbol={row.candidate.symbol} compact />
      </div>
      <div className="setup-inspector-actions">
        {handleAsk && <Button onClick={handleAsk} aria-label={`Ask Agent about ${row.candidate.symbol}`}>
          <MessageSquare size={14} aria-hidden="true" /> Ask Agent
        </Button>}
        <Button onClick={() => open(row.candidate)} aria-label={`Open ${row.candidate.symbol} chart`}>
          <LineChart size={14} aria-hidden="true" /> Chart
        </Button>
        <Button onClick={() => open(row.candidate, true)} aria-label={`Compare ${row.candidate.symbol}`}>Compare</Button>
      </div>
    </header>
    <SetupPriceHistory row={row} />
    <div className="setup-playbook-bar">
      <Picker label="Playbook" value={chosen} groups={groups} onChange={onPlaybookChange ?? setChosen} />
      <span className="setup-pill" data-tone={outcomeTone(outcome)}>{setupOutcomeLabel(outcome)}</span>
    </div>
    {matchedReason && <p className="setup-inspector-summary">{matchedReason}</p>}
    {evaluation ? <SetupRulesTable rules={evaluation.rules} off={!enabled} />
      : row.analysis ? <p className="setup-inspector-note">No evaluation data returned for {playbookNames[chosen]}.</p> : null}
  </article>;
}

export function ScanPlaybooksPane({ active, posture }: { active: readonly PlaybookId[]; posture?: Posture | null }) {
  return <div className="setup-playbooks-pane" aria-label="Playbooks for this scan">
    <header className="setup-playbooks-header">
      <h3>Playbooks for this scan</h3>
      {posture && <span className="setup-pill" data-tone={posture === "selective" ? "warn" : posture === "healthy" ? "up" : "muted"}>{posture}</span>}
    </header>
    <ul className="setup-playbooks-list">{setupPlaybookOrder.map((id) => {
      const isActive = active.includes(id);
      return <li key={id}>
        <strong>{playbookNames[id]}</strong>
        <span data-active={isActive}>{isActive ? "Active" : "Off in this market"}</span>
      </li>;
    })}</ul>
  </div>;
}
