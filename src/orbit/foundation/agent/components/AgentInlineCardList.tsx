import type { AgentInlineCard, HitlResolutionInput, RagCitationTarget } from "@/types/agentInlineCards";
import { AnalyticsInlineCard } from "./AnalyticsInlineCard";
import { HitlAlertCard } from "./HitlAlertCard";
import { HitlDraftCard } from "./HitlDraftCard";
import { PlaybookInlineCard } from "./PlaybookInlineCard";
import { QuoteInlineCard } from "./QuoteInlineCard";
import { RagCitationsCard } from "./RagCitationsCard";
import { SpecialistInvestigationCard } from "./SpecialistInvestigationCard";
import { TechnicalsInlineCard } from "./TechnicalsInlineCard";
import { ThesisBuilderCard } from "./ThesisBuilderCard";
import "./agentInlineCards.css";

interface AgentInlineCardListProps {
  cards: readonly AgentInlineCard[];
  onDraftPrompt?: (prompt: string) => void;
  onResolveHitl?: (input: HitlResolutionInput) => void;
  onOpenCitation?: (target: RagCitationTarget) => void;
}

function renderInlineCard(
  card: AgentInlineCard,
  onDraftPrompt?: (prompt: string) => void,
  onResolveHitl?: (input: HitlResolutionInput) => void,
  onOpenCitation?: (target: RagCitationTarget) => void,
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
    case "rag_citations":
      return <RagCitationsCard key={card.id} card={card} onOpenCitation={onOpenCitation} />;
    case "review_analytics":
      return <AnalyticsInlineCard key={card.id} card={card} />;
    case "specialist_investigation":
      return (
        <SpecialistInvestigationCard
          key={card.id}
          card={card}
          onDraftPrompt={onDraftPrompt}
          onOpenCitation={onOpenCitation}
        />
      );
    default:
      return null;
  }
}

export function AgentInlineCardList({ cards, onDraftPrompt, onResolveHitl, onOpenCitation }: AgentInlineCardListProps) {
  if (cards.length === 0) return null;
  return (
    <div className="agent-inline-card-list">
      {cards.map((card) => renderInlineCard(card, onDraftPrompt, onResolveHitl, onOpenCitation))}
    </div>
  );
}
