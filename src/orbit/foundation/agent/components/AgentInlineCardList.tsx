import type { AgentInlineCard, HitlResolutionInput } from "@/types/agentInlineCards";
import { HitlAlertCard } from "./HitlAlertCard";
import { HitlDraftCard } from "./HitlDraftCard";
import { PlaybookInlineCard } from "./PlaybookInlineCard";
import { QuoteInlineCard } from "./QuoteInlineCard";
import { TechnicalsInlineCard } from "./TechnicalsInlineCard";
import { ThesisBuilderCard } from "./ThesisBuilderCard";
import "./agentInlineCards.css";

interface AgentInlineCardListProps {
  cards: readonly AgentInlineCard[];
  onDraftPrompt?: (prompt: string) => void;
  onResolveHitl?: (input: HitlResolutionInput) => void;
}

function renderInlineCard(
  card: AgentInlineCard,
  onDraftPrompt?: (prompt: string) => void,
  onResolveHitl?: (input: HitlResolutionInput) => void,
) {
  switch (card.kind) {
    case "market_quote":
      return <QuoteInlineCard key={card.id} card={card} onDraftPrompt={onDraftPrompt} />;
    case "ticker_technicals":
      return <TechnicalsInlineCard key={card.id} card={card} onDraftPrompt={onDraftPrompt} />;
    case "playbook_evaluation":
      return <PlaybookInlineCard key={card.id} card={card} onDraftPrompt={onDraftPrompt} />;
    case "hitl_alert":
      return <HitlAlertCard key={card.id} card={card} onResolveHitl={onResolveHitl} />;
    case "hitl_draft":
      return <HitlDraftCard key={card.id} card={card} onResolveHitl={onResolveHitl} />;
    case "thesis_builder":
      return <ThesisBuilderCard key={card.id} card={card} onResolveHitl={onResolveHitl} />;
    default:
      return null;
  }
}

export function AgentInlineCardList({ cards, onDraftPrompt, onResolveHitl }: AgentInlineCardListProps) {
  if (cards.length === 0) return null;
  return (
    <div className="agent-inline-card-list">
      {cards.map((card) => renderInlineCard(card, onDraftPrompt, onResolveHitl))}
    </div>
  );
}
