import type { BentoTone } from "@/types/agentDock";
import type {
  PlaybookCardItem,
  PlaybookEvaluationCard,
  PlaybookRuleCheck,
} from "@/types/agentInlineCards";
import {
  countPassingRules,
  formatRuleValue,
  playbookDisplayName,
} from "../domain/inlineCardMetrics";

interface PlaybookInlineCardProps {
  card: PlaybookEvaluationCard;
  onDraftPrompt?: (prompt: string) => void;
}

function resolveCardBadge(card: PlaybookEvaluationCard): { label: string; tone: BentoTone } {
  if (card.status === "unavailable") return { label: "Unavailable", tone: "down" };
  const matched = card.playbooks.filter((item) => item.match === true).length;
  if (matched > 0) return { label: `${matched} matched`, tone: "up" };
  if (card.playbooks.some((item) => item.near_miss)) return { label: "Near miss", tone: "warn" };
  return { label: "No match", tone: "neutral" };
}

function resolveItemStatus(item: PlaybookCardItem): { label: string; tone: BentoTone } {
  if (item.match === true) return { label: "Match", tone: "up" };
  if (item.near_miss) return { label: "Near miss", tone: "warn" };
  return { label: "No match", tone: "neutral" };
}

function PlaybookRuleRow({ rule }: { rule: PlaybookRuleCheck }) {
  const state = rule.passed === true ? "pass" : rule.passed === false ? "fail" : "missing";
  const indicator = state === "pass" ? "✓" : state === "fail" ? "✗" : "—";
  const indicatorLabel = state === "pass" ? "Passed" : state === "fail" ? "Failed" : "Missing";
  return (
    <li className="agent-playbook-rule" data-state={state}>
      <span className="agent-playbook-rule-icon" role="img" aria-label={indicatorLabel}>{indicator}</span>
      <span className="agent-playbook-rule-name">{rule.rule}</span>
      <span className="agent-playbook-rule-vals">
        <span className="agent-playbook-rule-observed">{formatRuleValue(rule.observed)}</span>
        {rule.required !== undefined && rule.required !== null && (
          <span className="agent-playbook-rule-required"> / {formatRuleValue(rule.required)}</span>
        )}
      </span>
    </li>
  );
}

function PlaybookItemDetails({ item }: { item: PlaybookCardItem }) {
  const { passed, total } = countPassingRules(item);
  const status = resolveItemStatus(item);
  return (
    <details className="agent-playbook-details">
      <summary className="agent-playbook-summary">
        <span className="agent-playbook-name">{playbookDisplayName(item.id)}</span>
        <span className="agent-playbook-summary-meta">
          <span className="agent-playbook-count">{passed}/{total}</span>
          <span className="agent-inline-badge" data-tone={status.tone}>{status.label}</span>
        </span>
      </summary>
      <ul className="agent-playbook-rules">
        {item.rules.map((rule, index) => (
          <PlaybookRuleRow key={`${item.id}-${rule.rule}-${index}`} rule={rule} />
        ))}
      </ul>
    </details>
  );
}

export function PlaybookInlineCard({ card, onDraftPrompt }: PlaybookInlineCardProps) {
  const badge = resolveCardBadge(card);
  const showFooter = Boolean(card.daily_as_of) || Boolean(onDraftPrompt);
  const emptyText = card.status === "unavailable"
    ? `Playbook evaluation unavailable for ${card.symbol}.`
    : `No playbook evaluations available for ${card.symbol}.`;
  return (
    <article className="agent-inline-card" data-kind="playbook_evaluation" aria-label={`${card.symbol} playbook evaluation`}>
      <header className="agent-inline-card-head">
        <div className="agent-inline-card-title">
          <strong className="agent-inline-card-symbol">{card.symbol}</strong>
          <span className="agent-inline-card-kind">Playbooks</span>
        </div>
        <span className="agent-inline-badge" data-tone={badge.tone}>{badge.label}</span>
      </header>
      {card.status === "unavailable" || card.playbooks.length === 0 ? (
        <p className="agent-inline-card-empty">{emptyText}</p>
      ) : (
        <div className="agent-playbook-list">
          {card.playbooks.map((item) => <PlaybookItemDetails key={item.id} item={item} />)}
        </div>
      )}
      {showFooter && (
        <footer className="agent-inline-card-foot">
          {card.daily_as_of && <span className="agent-inline-card-meta">Daily bars as of {card.daily_as_of}</span>}
          {onDraftPrompt && (
            <button type="button" className="agent-inline-card-action" onClick={() => onDraftPrompt(`Check ${card.symbol} quote`)}>
              Get quote
            </button>
          )}
        </footer>
      )}
    </article>
  );
}
