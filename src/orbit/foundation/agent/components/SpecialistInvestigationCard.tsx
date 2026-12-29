import { Button } from "@ui-sdk/react/button";
import type { BentoTone } from "@/types/agentDock";
import type {
  RagCitationItem,
  RagCitationTarget,
  SpecialistInvestigationCard as SpecialistInvestigationCardModel,
  SpecialistSection,
  SpecialistSeverity,
  SpecialistVerdict,
} from "@/types/agentInlineCards";
import { citationSourceLabel } from "../domain/citationNavigation";
import "./specialistInvestigationCard.css";

interface SpecialistInvestigationCardProps {
  card: SpecialistInvestigationCardModel;
  onDraftPrompt?: (prompt: string) => void;
  onOpenCitation?: (target: RagCitationTarget) => void;
}

function verdictBadge(verdict: SpecialistVerdict): { label: string; tone: BentoTone } {
  if (verdict === "clear") return { label: "Clear", tone: "up" };
  if (verdict === "caution") return { label: "Caution", tone: "warn" };
  if (verdict === "high_risk") return { label: "High risk", tone: "down" };
  return { label: "Partial", tone: "neutral" };
}

function severityBadge(severity: SpecialistSeverity): { label: string; tone: BentoTone } {
  if (severity === "clear") return { label: "Clear", tone: "up" };
  if (severity === "warn") return { label: "Watch", tone: "warn" };
  if (severity === "risk") return { label: "Risk", tone: "down" };
  if (severity === "private") return { label: "Private", tone: "neutral" };
  if (severity === "unavailable") return { label: "Unavailable", tone: "neutral" };
  return { label: "Info", tone: "neutral" };
}

function SpecialistRow({ section }: { section: SpecialistSection }) {
  const badge = severityBadge(section.severity);
  const openByDefault = section.severity === "risk" || section.severity === "warn";
  return (
    <li className="agent-specialist-row" data-specialist={section.specialist}>
      <details open={openByDefault}>
        <summary className="agent-specialist-row-summary">
          <span className="agent-specialist-row-left">
            <span className="agent-specialist-row-label">{section.label}</span>
            <span className="agent-specialist-row-headline">{section.headline}</span>
          </span>
          <span className="agent-inline-badge" data-tone={badge.tone}>{badge.label}</span>
        </summary>
        {section.details.length > 0 && (
          <ul className="agent-specialist-details">
            {section.details.map((line, idx) => <li key={`${section.specialist}-${idx}`}>{line}</li>)}
          </ul>
        )}
      </details>
    </li>
  );
}

function SpecialistCitationsBlock({
  citations,
  onOpenCitation,
}: {
  citations: readonly RagCitationItem[];
  onOpenCitation?: (target: RagCitationTarget) => void;
}) {
  if (citations.length === 0) return null;
  return (
    <div className="agent-specialist-citations">
      <span className="agent-specialist-citations-title">Cited local history</span>
      <ol className="agent-rag-list">
        {citations.map((item) => (
          <li key={item.chunk_id} className="agent-rag-item">
            <div className="agent-rag-item-head">
              <span className="agent-rag-ref">[{item.ref}]</span>
              <span className="agent-rag-kind" data-kind={item.source_kind}>{citationSourceLabel(item.source_kind)}</span>
              <span className="agent-rag-title-btn">{item.title}</span>
              {onOpenCitation && (
                <Button type="button" className="agent-rag-open-btn" onClick={() => onOpenCitation(item.target)}>
                  Open
                </Button>
              )}
            </div>
          </li>
        ))}
      </ol>
    </div>
  );
}

function SpecialistQuickActions({ symbol, onDraftPrompt }: { symbol: string; onDraftPrompt?: (prompt: string) => void }) {
  if (!onDraftPrompt) return null;
  return (
    <footer className="agent-specialist-actions">
      <Button type="button" onClick={() => onDraftPrompt(`Draft a swing plan for ${symbol}`)}>Draft plan</Button>
      <Button type="button" onClick={() => onDraftPrompt(`Alert me if ${symbol} crosses above `)}>Prepare alert</Button>
    </footer>
  );
}

export function SpecialistInvestigationCard({ card, onDraftPrompt, onOpenCitation }: SpecialistInvestigationCardProps) {
  const badge = verdictBadge(card.verdict);
  const privacyLine = `Read-only · Positions ${card.shared_positions ? "shared" : "private"} · Memory ${card.used_memory ? "included" : "off"}`;
  return (
    <section
      className="agent-inline-card agent-specialist-card"
      data-card-kind="specialist_investigation"
      aria-label={`${card.symbol} specialist investigation`}
    >
      <header className="agent-inline-card-head">
        <div className="agent-inline-card-title">
          <span className="agent-inline-card-symbol">{card.symbol}</span>
          <span className="agent-inline-card-kind">Specialist check</span>
        </div>
        <span className="agent-inline-badge" data-tone={badge.tone}>{badge.label}</span>
      </header>
      <p className="agent-specialist-summary">{card.summary}</p>
      <p className="agent-specialist-privacy">{privacyLine}</p>
      <ul className="agent-specialist-list" aria-label="Specialist checks">
        {card.sections.map((section) => <SpecialistRow key={section.specialist} section={section} />)}
      </ul>
      <SpecialistCitationsBlock citations={card.citations} onOpenCitation={onOpenCitation} />
      <SpecialistQuickActions symbol={card.symbol} onDraftPrompt={onDraftPrompt} />
    </section>
  );
}
