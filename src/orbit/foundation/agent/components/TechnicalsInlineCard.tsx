import type { BentoTone } from "@/types/agentDock";
import type { TickerTechnicalsCard } from "@/types/agentInlineCards";
import { buildTechnicalsCardTiles } from "../domain/inlineCardMetrics";
import { AgentBentoGrid } from "./AgentBentoGrid";

interface TechnicalsInlineCardProps {
  card: TickerTechnicalsCard;
  onDraftPrompt?: (prompt: string) => void;
}

function resolveTechnicalsBadge(card: TickerTechnicalsCard): { label: string; tone: BentoTone } | null {
  if (card.status === "unavailable") return { label: "Unavailable", tone: "down" };
  if (typeof card.earnings_days === "number" && Number.isFinite(card.earnings_days)) {
    return {
      label: `Earnings in ${card.earnings_days}d`,
      tone: card.earnings_days <= 5 ? "warn" : "neutral",
    };
  }
  return null;
}

export function TechnicalsInlineCard({ card, onDraftPrompt }: TechnicalsInlineCardProps) {
  const tiles = buildTechnicalsCardTiles(card);
  const badge = resolveTechnicalsBadge(card);
  const showFooter = Boolean(card.daily_as_of) || Boolean(onDraftPrompt);
  return (
    <article className="agent-inline-card" data-kind="ticker_technicals" aria-label={`${card.symbol} technicals`}>
      <header className="agent-inline-card-head">
        <div className="agent-inline-card-title">
          <strong className="agent-inline-card-symbol">{card.symbol}</strong>
          <span className="agent-inline-card-kind">Technicals</span>
        </div>
        {badge && <span className="agent-inline-badge" data-tone={badge.tone}>{badge.label}</span>}
      </header>
      {tiles.length > 0 ? (
        <AgentBentoGrid tiles={tiles} ariaLabel={`${card.symbol} technical metrics`} />
      ) : (
        <p className="agent-inline-card-empty">Technical snapshot unavailable for {card.symbol}.</p>
      )}
      {showFooter && (
        <footer className="agent-inline-card-foot">
          {card.daily_as_of && <span className="agent-inline-card-meta">Daily bars as of {card.daily_as_of}</span>}
          {onDraftPrompt && (
            <button
              type="button"
              className="agent-inline-card-action"
              onClick={() => onDraftPrompt(`Check ${card.symbol} playbooks`)}
            >
              Check playbooks
            </button>
          )}
        </footer>
      )}
    </article>
  );
}
