import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { agentApi } from "@/services/agentApi";
import type { AgentStatus, DebriefMetrics, ProviderSelection } from "@/types/agent";
import type { PreMarketMetrics } from "@/types/agentBrief";
import type { RegisteredReview, ReviewResponse } from "@/types/agentReview";
import { AgentDock } from "../AgentDock";
import { useFoundationPreferences } from "../preferences";
import {
  DOCK_WIDTH_BOUNDS,
  buildDebriefBentoTiles,
  buildPreMarketBentoTiles,
  buildReviewBentoTiles,
  clampDockWidth,
  resolveAutoDockTab,
} from "./domain/dockBentoMetrics";

const connection: ProviderSelection = { provider: "openai", model: null, custom_images: false, custom_tools: false };
const connectedRuntime: AgentStatus = {
  settings: { connection, share_positions: false, memory_level: 1 },
  credential: "configured",
  credentials: { openai: "configured", openrouter: "missing", vercel: "missing" },
  supports_images: false,
  supports_tools: false,
  memory: [],
  cli_available: false,
};

const sampleReviewTarget: RegisteredReview = {
  id: "rev-iren",
  identity: "setup:123",
  label: "IREN · Momentum setup",
  selection: { kind: "setup", conid: 123 },
};

const sampleReviewResponse: ReviewResponse = {
  status: "local_only",
  content: "",
  target_label: "IREN setup",
  checks: [],
  shared_positions: false,
  used_memory: false,
  review: {
    label: "IREN · Momentum setup",
    status: "ready",
    findings: [{
      code: "setup_rules_failed",
      title: "5 of 6 rules pass",
      detail: "Waiting for RS confirmation.",
      evidence: ["RS 74"],
      recheck: "Confirm RS above 80.",
      severity: "warning",
      field: null,
      node_id: null,
    }],
    observed_at: "2026-12-24T09:00:00Z",
    valid_until: null,
    review_id: "r".repeat(64),
  },
};

function renderDock(props: Partial<React.ComponentProps<typeof AgentDock>> = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(["agent", "status"], connectedRuntime);
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/ideas"]}>
        <AgentDock
          open
          overlay={false}
          pinned={false}
          ticker="IREN"
          brokerScope="paper:7497"
          onClearReview={vi.fn()}
          onClose={vi.fn()}
          onTogglePin={vi.fn()}
          onRestoreFocus={vi.fn()}
          {...props}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("dockBentoMetrics domain helpers", () => {
  it("clamps dock widths to [420, 540] with 460 fallback", () => {
    expect(clampDockWidth(undefined)).toBe(DOCK_WIDTH_BOUNDS.defaultWidth);
    expect(clampDockWidth(Number.NaN)).toBe(460);
    expect(clampDockWidth(300)).toBe(420);
    expect(clampDockWidth(488.4)).toBe(488);
    expect(clampDockWidth(700)).toBe(540);
  });

  it("routes auto-tab events deterministically", () => {
    expect(resolveAutoDockTab({ type: "review_requested" })).toBe("audit");
    expect(resolveAutoDockTab({ type: "coaching_requested" })).toBe("brief");
    expect(resolveAutoDockTab({ type: "prompt_drafted" })).toBe("copilot");
    expect(resolveAutoDockTab({ type: "chat_submitted" })).toBe("copilot");
  });

  it("builds review, pre-market, and debrief bento tiles", () => {
    const reviewTiles = buildReviewBentoTiles(sampleReviewTarget, sampleReviewResponse.review);
    expect(reviewTiles.map((tile) => tile.id)).toEqual(["status", "scope", "focus", "next"]);
    expect(reviewTiles[0].value).toBe("1 Warn");

    const preMarket: PreMarketMetrics = {
      session_date: "2026-12-24",
      posture: "healthy",
      leading_sectors: ["Semis", "Software"],
      lagging_sectors: ["Energy"],
      overnight_open_plans: 1,
      watching_plans: 4,
      active_alerts: 2,
      earnings_within_5d: ["IREN"],
      top_matched_symbols: ["IREN", "NVDA"],
    };
    const preTiles = buildPreMarketBentoTiles(preMarket);
    expect(preTiles).toHaveLength(4);
    expect(preTiles[0]).toMatchObject({ label: "Market stance", value: "Healthy", tone: "up" });
    expect(preTiles[2].value).toBe("1 / 2");

    const debrief: DebriefMetrics = {
      session_date: "2026-12-24",
      closed_trades: 3,
      open_trades: 1,
      net_realized_usd: "420.00",
      average_r: "1.10",
      avg_slippage_cents: "2",
      followed_plan_count: 2,
      deviated_count: 1,
      unmatched_count: 0,
      overnight_open_plans: 1,
      overnight_holdings_shared: null,
    };
    const debriefTiles = buildDebriefBentoTiles(debrief);
    expect(debriefTiles).toHaveLength(4);
    expect(debriefTiles[1]).toMatchObject({ value: "$420.00", tone: "up" });
    expect(debriefTiles[3]).toMatchObject({ value: "2 / 3", tone: "warn" });
  });
});

describe("AgentDock Part 2 Floating Co-Pilot Sheet", () => {
  beforeEach(() => {
    useFoundationPreferences.setState({ agentDockWidth: 460 });
    vi.spyOn(agentApi, "status").mockResolvedValue(connectedRuntime);
    vi.spyOn(agentApi, "review").mockResolvedValue(sampleReviewResponse);
    vi.spyOn(agentApi, "debrief").mockResolvedValue({
      status: "answered",
      metrics: {
        session_date: "2026-12-24",
        closed_trades: 2,
        open_trades: 0,
        net_realized_usd: "150",
        average_r: "0.75",
        avg_slippage_cents: null,
        followed_plan_count: 2,
        deviated_count: 0,
        unmatched_count: 0,
        overnight_open_plans: 0,
        overnight_holdings_shared: null,
      },
      content: "paper debrief for session 1",
      checks: [],
      shared_positions: false,
      used_memory: false,
    });
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("supports 3-way tab switching and keyboard arrow navigation", () => {
    renderDock();
    const copilotTab = screen.getByRole("tab", { name: "Co-Pilot" });
    const auditTab = screen.getByRole("tab", { name: /Rule Audit/i });
    const briefTab = screen.getByRole("tab", { name: /Session Brief/i });

    expect(copilotTab.getAttribute("aria-selected")).toBe("true");
    fireEvent.keyDown(copilotTab, { key: "ArrowRight" });
    expect(auditTab.getAttribute("aria-selected")).toBe("true");
    expect(document.activeElement).toBe(auditTab);
    fireEvent.keyDown(auditTab, { key: "ArrowRight" });
    expect(briefTab.getAttribute("aria-selected")).toBe("true");
    fireEvent.keyDown(briefTab, { key: "Home" });
    expect(copilotTab.getAttribute("aria-selected")).toBe("true");
  });

  it("resizes via keyboard arrows and resets on double-click", () => {
    renderDock();
    const handle = screen.getByRole("separator", { name: "Resize Orbit Agent panel" });
    expect(handle.getAttribute("aria-valuenow")).toBe("460");

    fireEvent.keyDown(handle, { key: "ArrowLeft" });
    expect(handle.getAttribute("aria-valuenow")).toBe("476");
    fireEvent.keyDown(handle, { key: "End" });
    expect(handle.getAttribute("aria-valuenow")).toBe("540");
    fireEvent.keyDown(handle, { key: "Home" });
    expect(handle.getAttribute("aria-valuenow")).toBe("420");
    fireEvent.doubleClick(handle);
    expect(handle.getAttribute("aria-valuenow")).toBe("460");
  });

  it("auto-switches to Session Brief on EOD Debrief click and shows output", async () => {
    renderDock();
    fireEvent.click(screen.getByRole("button", { name: "EOD Debrief" }));
    await waitFor(() => {
      expect(screen.getByText("paper debrief for session 1")).toBeTruthy();
    });
    expect(screen.getByRole("tab", { name: /Session Brief/i }).getAttribute("aria-selected")).toBe("true");
    expect(screen.getByText("$150")).toBeTruthy();
  });

  it("keeps Clear context reachable on Co-Pilot tab when reviewTarget is active", async () => {
    const onClearReview = vi.fn();
    renderDock({ reviewTarget: sampleReviewTarget, onClearReview });
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Clear context" })).toBeTruthy();
    });
    fireEvent.click(screen.getByRole("button", { name: "Clear context" }));
    expect(onClearReview).toHaveBeenCalledTimes(1);
  });

  it("renders wrapping prompt pills and keeps exact question button text", () => {
    renderDock();
    const pillContainer = document.querySelector(".agent-prompt-pills");
    expect(pillContainer).toBeTruthy();
    const pillButtons = pillContainer?.querySelectorAll("button.agent-prompt-pill") ?? [];
    expect(pillButtons.length).toBeGreaterThan(0);
    expect(screen.getByRole("textbox", { name: "Message the agent" })).toBeTruthy();
  });
});
