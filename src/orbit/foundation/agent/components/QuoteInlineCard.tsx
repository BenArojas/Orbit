import type { BentoTone } from "@/types/agentDock";
import type { MarketQuoteCard } from "@/types/agentInlineCards";
import { buildQuoteCardTiles } from "../domain/inlineCardMetrics";
import { AgentBentoGrid } from "./AgentBentoGrid";

interface QuoteInlineCardProps {
  card: MarketQuoteCard;
  onDraftPrompt?: (prompt: string) => void;
}

function resolveQuoteBadge(card: MarketQuoteCard): { label: string; tone: BentoTone } {
  if (card.status === "unavailable") return { label: "Unavailable", tone: "down" };
  const raw = card.market_data_type?.trim().toLowerCase();
  if (raw === "live") return { label: "Live", tone: "up" };
  if (raw === "delayed") return { label: "Delayed", tone: "warn" };
  if (raw === "frozen" || raw === "delayed_frozen") return { label: "Delayed", tone: "warn" };
  return { label: card.entry_data_eligible ? "Live" : "Delayed", tone: card.entry_data_eligible ? "up" : "warn" };
}

export function QuoteInlineCard({ card, onDraftPrompt }: QuoteInlineCardProps) {
  const tiles = buildQuoteCardTiles(card);
  const badge = resolveQuoteBadge(card);
  return (
    <article className="agent-inline-card" data-kind="market_quote" aria-label={`${card.symbol} market quote`}>
      <header className="agent-inline-card-head">
        <div className="agent-inline-card-title">
          <strong className="agent-inline-card-symbol">{card.symbol}</strong>
          <span className="agent-inline-card-kind">Quote</span>
        </div>
        <span className="agent-inline-badge" data-tone={badge.tone}>{badge.label}</span>
      </header>
      {tiles.length > 0 ? (
        <AgentBentoGrid tiles={tiles} ariaLabel={`${card.symbol} quote metrics`} />
      ) : (
        <p className="agent-inline-card-empty">Fresh IBKR quote unavailable for {card.symbol}.</p>
      )}
      {onDraftPrompt && (
        <footer className="agent-inline-card-foot">
          <button
            type="button"
            className="agent-inline-card-action"
            onClick={() => onDraftPrompt(`Check ${card.symbol} playbooks`)}
          >
            Check playbooks
          </button>
        </footer>
      )}
    </article>
  );
}
