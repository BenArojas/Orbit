import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { SpecialistInvestigationCard as SpecialistCardModel } from "@/types/agentInlineCards";
import { AgentInlineCardList } from "./components/AgentInlineCardList";

const BASE_CARD: SpecialistCardModel = {
  kind: "specialist_investigation",
  id: "card-0-spec-1",
  symbol: "NVDA",
  playbook_id: "lpb",
  status: "partial",
  verdict: "high_risk",
  summary: "High risk flagged by Catalysts.",
  sections: [
    {
      specialist: "playbooks",
      label: "Playbooks",
      severity: "clear",
      headline: "1 playbook match (LPB)",
      details: ["Market stance: healthy", "Matched playbooks: LPB"],
      privacy_gated: false,
    },
    {
      specialist: "catalysts",
      label: "Catalysts",
      severity: "risk",
      headline: "Earnings in 1 day",
      details: ["Scheduled earnings: 2026-12-31 (gap risk can bypass stops)."],
      privacy_gated: false,
    },
    {
      specialist: "portfolio_risk",
      label: "Portfolio Risk",
      severity: "private",
      headline: "Positions kept private",
      details: ["Enable position sharing in Agent Settings to include open-exposure checks."],
      privacy_gated: true,
    },
    {
      specialist: "memory",
      label: "Trade Memory",
      severity: "info",
      headline: "1 past record cited",
      details: ["Found 1 relevant local record."],
      privacy_gated: false,
    },
  ],
  citations: [
    {
      ref: 1,
      chunk_id: "trade:plan-1",
      source_kind: "trade",
      title: "NVDA LPB trade (Oct 14)",
      symbol: "NVDA",
      as_of: "2026-10-14",
      excerpt: "Exited early before earnings report.",
      relevance: "high",
      target: { kind: "trade", source_id: "plan-1", symbol: "NVDA" },
    },
  ],
  shared_positions: false,
  used_memory: true,
  as_of: "2026-12-29",
};

describe("SpecialistInvestigationCard", () => {
  it("renders verdict, all 4 specialist rows, privacy receipt, and clickable citations", () => {
    const onDraftPrompt = vi.fn();
    const onOpenCitation = vi.fn();

    render(
      <AgentInlineCardList
        cards={[BASE_CARD]}
        onDraftPrompt={onDraftPrompt}
        onOpenCitation={onOpenCitation}
      />,
    );

    expect(screen.getByRole("region", { name: "NVDA specialist investigation" })).toBeInTheDocument();
    expect(screen.getByText("High risk")).toBeInTheDocument();
    expect(screen.getByText("Read-only · Positions private · Memory included")).toBeInTheDocument();
    expect(screen.getByText("1 playbook match (LPB)")).toBeInTheDocument();
    expect(screen.getByText("Earnings in 1 day")).toBeInTheDocument();
    expect(screen.getByText("Positions kept private")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Open" }));
    expect(onOpenCitation).toHaveBeenCalledWith({ kind: "trade", source_id: "plan-1", symbol: "NVDA" });

    fireEvent.click(screen.getByRole("button", { name: "Draft plan" }));
    expect(onDraftPrompt).toHaveBeenCalledWith("Draft a swing plan for NVDA");
  });

  it("handles private memory mode without rendering citations", () => {
    const privateCard: SpecialistCardModel = {
      ...BASE_CARD,
      verdict: "partial",
      summary: "Partial check — some local or broker sources were private or unavailable.",
      citations: [],
      used_memory: false,
    };

    render(<AgentInlineCardList cards={[privateCard]} />);
    expect(screen.getByText("Partial")).toBeInTheDocument();
    expect(screen.getByText("Read-only · Positions private · Memory off")).toBeInTheDocument();
    expect(screen.queryByText("Cited local history")).not.toBeInTheDocument();
  });
});
