import type { AgentInlineCard } from "@/types/agentInlineCards";
import { PlaybookInlineCard } from "./PlaybookInlineCard";
import { QuoteInlineCard } from "./QuoteInlineCard";
import { TechnicalsInlineCard } from "./TechnicalsInlineCard";
import "./agentInlineCards.css";

interface AgentInlineCardListProps {
  cards: readonly AgentInlineCard[];
  onDraftPrompt?: (prompt: string) => void;
}

function renderInlineCard(card: AgentInlineCard, onDraftPrompt?: (prompt: string) => void) {
  switch (card.kind) {
    case "market_quote":
      return <QuoteInlineCard key={card.id} card={card} onDraftPrompt={onDraftPrompt} />;
    case "ticker_technicals":
      return <TechnicalsInlineCard key={card.id} card={card} onDraftPrompt={onDraftPrompt} />;
    case "playbook_evaluation":
      return <PlaybookInlineCard key={card.id} card={card} onDraftPrompt={onDraftPrompt} />;
    default:
      return null;
  }
}

export function AgentInlineCardList({ cards, onDraftPrompt }: AgentInlineCardListProps) {
  if (cards.length === 0) return null;
  return (
    <div className="agent-inline-card-list">
      {cards.map((card) => renderInlineCard(card, onDraftPrompt))}
    </div>
  );
}
