import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { RagCitationsCard as RagCitationsCardModel } from "@/types/agentInlineCards";
import { RagCitationsCard } from "./components/RagCitationsCard";
import { citationRoute } from "./domain/citationNavigation";

const SAMPLE_CARD: RagCitationsCardModel = {
  kind: "rag_citations",
  id: "card-0-rag-abc",
  query: "NVDA breakout chases",
  status: "available",
  backend: "sqlite_vec",
  citations: [
    {
      ref: 1,
      chunk_id: "debrief:2026-12-18:0",
      source_kind: "debrief",
      title: "EOD Debrief · 2026-12-18",
      as_of: "2026-12-18",
      excerpt: "Avoided chasing extended NVDA breakouts in defensive tape.",
      relevance: "high",
      target: {
        kind: "debrief",
        source_id: "2026-12-18",
        session_date: "2026-12-18",
      },
    },
    {
      ref: 2,
      chunk_id: "trade:plan-42:0",
      source_kind: "trade",
      title: "NVDA LPB (2026-12-17)",
      symbol: "NVDA",
      as_of: "2026-12-17",
      excerpt: "Followed plan with clean 20 SMA entry.",
      relevance: "medium",
      target: {
        kind: "trade",
        source_id: "plan-42",
        symbol: "NVDA",
      },
    },
  ],
};

describe("citationRoute", () => {
  it("maps trade, debrief, and playbook targets to Orbit routes", () => {
    expect(citationRoute({ kind: "trade", source_id: "plan-42", symbol: "NVDA" })).toBe(
      "/review?planId=plan-42&symbol=NVDA",
    );
    expect(citationRoute({ kind: "debrief", source_id: "2026-12-18", session_date: "2026-12-18" })).toBe(
      "/review?debriefDate=2026-12-18",
    );
    expect(citationRoute({ kind: "playbook", source_id: "lpb", playbook_id: "lpb" })).toBe(
      "/settings?tab=playbooks&playbook=lpb",
    );
  });
});

describe("RagCitationsCard", () => {
  it("renders citations, toggles excerpts, and invokes onOpenCitation", () => {
    const onOpenCitation = vi.fn();
    render(<RagCitationsCard card={SAMPLE_CARD} onOpenCitation={onOpenCitation} />);

    expect(screen.getByText("2 sources")).toBeInTheDocument();
    expect(screen.getByText("Hybrid")).toBeInTheDocument();
    expect(screen.getByText("Avoided chasing extended NVDA breakouts in defensive tape.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "NVDA LPB (2026-12-17)" }));
    expect(screen.getByText("Followed plan with clean 20 SMA entry.")).toBeInTheDocument();

    const openButtons = screen.getAllByRole("button", { name: "Open" });
    fireEvent.click(openButtons[1]);
    expect(onOpenCitation).toHaveBeenCalledWith({
      kind: "trade",
      source_id: "plan-42",
      symbol: "NVDA",
    });
  });

  it("renders unavailable note when no matches exist", () => {
    render(
      <RagCitationsCard
        card={{
          kind: "rag_citations",
          id: "card-empty",
          query: "nothing",
          status: "unavailable",
          backend: "fts_only",
          citations: [],
          note: "Private memory mode is enabled.",
        }}
      />,
    );
    expect(screen.getByText("No matches")).toBeInTheDocument();
    expect(screen.getByText("Keyword")).toBeInTheDocument();
    expect(screen.getByText("Private memory mode is enabled.")).toBeInTheDocument();
  });
});
