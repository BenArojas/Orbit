import { useState } from "react";
import { Button } from "@ui-sdk/react/button";
import type { RagCitationItem, RagCitationsCard as RagCitationsCardModel, RagCitationTarget } from "@/types/agentInlineCards";
import { citationSourceLabel } from "../domain/citationNavigation";

interface RagCitationsCardProps {
  card: RagCitationsCardModel;
  onOpenCitation?: (target: RagCitationTarget) => void;
}

function CitationRow({
  item,
  expanded,
  onToggle,
  onOpenCitation,
}: {
  item: RagCitationItem;
  expanded: boolean;
  onToggle: () => void;
  onOpenCitation?: (target: RagCitationTarget) => void;
}) {
  return (
    <li className="agent-rag-item">
      <div className="agent-rag-item-head">
        <span className="agent-rag-ref">[{item.ref}]</span>
        <span className="agent-rag-kind" data-kind={item.source_kind}>
          {citationSourceLabel(item.source_kind)}
        </span>
        <button
          type="button"
          className="agent-rag-title-btn"
          aria-expanded={expanded}
          onClick={onToggle}
        >
          {item.title}
        </button>
        {onOpenCitation && (
          <Button
            type="button"
            className="agent-rag-open-btn"
            onClick={() => onOpenCitation(item.target)}
          >
            Open
          </Button>
        )}
      </div>
      {expanded && <p className="agent-rag-excerpt">{item.excerpt}</p>}
    </li>
  );
}

export function RagCitationsCard({ card, onOpenCitation }: RagCitationsCardProps) {
  const [expandedId, setExpandedId] = useState<string | null>(
    card.citations[0]?.chunk_id ?? null,
  );
  const modeLabel = card.backend === "fts_only" ? "Keyword" : "Hybrid";
  const countLabel =
    card.citations.length === 0
      ? "No matches"
      : `${card.citations.length} source${card.citations.length === 1 ? "" : "s"}`;

  return (
    <section
      className="agent-inline-card agent-rag-card"
      aria-label={`Trading memory sources for ${card.query}`}
    >
      <header className="agent-inline-card-head">
        <div className="agent-inline-card-title">
          <span className="agent-inline-card-symbol">Memory</span>
          <span className="agent-inline-card-kind">{countLabel}</span>
        </div>
        <span className="agent-inline-badge">{modeLabel}</span>
      </header>
      {card.citations.length > 0 ? (
        <ol className="agent-rag-list">
          {card.citations.map((item) => (
            <CitationRow
              key={item.chunk_id}
              item={item}
              expanded={expandedId === item.chunk_id}
              onToggle={() =>
                setExpandedId((cur) => (cur === item.chunk_id ? null : item.chunk_id))
              }
              onOpenCitation={onOpenCitation}
            />
          ))}
        </ol>
      ) : (
        <p className="agent-rag-empty">
          {card.note || "No matching local trade notes, debriefs, or playbooks found."}
        </p>
      )}
    </section>
  );
}
