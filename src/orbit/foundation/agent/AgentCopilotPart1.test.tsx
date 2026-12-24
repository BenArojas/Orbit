import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { agentApi } from "@/services/agentApi";
import type { AgentStatus, AgentStreamChunk, ProviderSelection } from "@/types/agent";
import type { RegisteredReview, ReviewResponse, ReviewSnapshot } from "@/types/agentReview";
import { AgentDock } from "../AgentDock";
import { setupReviewSelection } from "../ideas/useSetupComparison";
import { reviewSubjectIdentity } from "./domain/reviewSubject";
import { useAgentDockConversation } from "./useAgentDockConversation";
import { useAgentReview } from "./useAgentReview";

const connection: ProviderSelection = { provider: "openai", model: null, custom_images: false, custom_tools: false };
const connectedRuntime: AgentStatus = {
  settings: { connection, share_positions: false, memory_level: 2 },
  credential: "configured",
  credentials: { openai: "configured", openrouter: "missing", vercel: "missing" },
  supports_images: true,
  supports_tools: true,
  memory: [],
  behavioral_memory: {
    posture_edges: [],
    session_guardrails: {
      closed_today: 1,
      consecutive_losses_today: 0,
      net_realized_r_today: "1.2000",
      opening_30m_average_r: "1.2000",
      midday_average_r: null,
    },
  },
  cli_available: false,
};

function makeReviewResponse(overrides: Partial<ReviewSnapshot> = {}): ReviewResponse {
  return {
    status: "local_only",
    content: "",
    target_label: "PRCH setup",
    checks: [],
    shared_positions: false,
    used_memory: false,
    review: {
      label: "PRCH setup",
      status: "ready",
      findings: [{
        code: "setup_rules_failed",
        title: "5 of 6 playbook rules pass",
        detail: "Held back by: Published RS.",
        evidence: [],
        recheck: "Watch whether published rs improves on completed bars.",
        severity: "warning",
        field: null,
        node_id: null,
      }],
      observed_at: "2026-12-23T16:31:00Z",
      valid_until: null,
      review_id: "a".repeat(64),
      ...overrides,
    },
  };
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe("Part 1 Co-Pilot stability & capabilities", () => {
  it("ignores volatile timestamps and rotating refs in reviewSubjectIdentity", () => {
    const first = reviewSubjectIdentity({
      label: "PRCH · Leader pullback",
      observedAt: "2026-12-23T16:31:00Z",
      selection: {
        kind: "setup", conid: 501, timeframe: "1d", connection_id: "conn-1",
        selected_ref: "ev_first_000000000000000000", sector_ref: "sr_first_000000000000000000",
        snapshot_id: "board-1", source: "all", playbook_id: "lpb",
      },
    });
    const second = reviewSubjectIdentity({
      label: "PRCH · Leader pullback",
      observedAt: "2026-12-23T16:31:05Z",
      selection: {
        kind: "setup", conid: 501, timeframe: "1d", connection_id: "conn-1",
        selected_ref: "ev_second_00000000000000000", sector_ref: "sr_second_00000000000000000",
        snapshot_id: "board-2", source: "all", playbook_id: "lpb",
      },
    });
    const changedPlaybook = reviewSubjectIdentity({
      label: "PRCH · Breakout",
      selection: {
        kind: "setup", conid: 501, timeframe: "1d", connection_id: "conn-1",
        selected_ref: "ev_second_00000000000000000", source: "all", playbook_id: "bo",
      },
    });
    expect(first).toBe(second);
    expect(changedPlaybook).not.toBe(first);
  });

  it("keeps ready findings & dialogue visible across 5s quote TTL refreshes and renders local drafts synchronously", async () => {
    const draftTarget: RegisteredReview = {
      id: "draft-1", identity: "local-draft", label: "Plan draft", findings: [],
    };
    const draftHook = renderHook(() => useAgentReview(draftTarget, "paper", connectedRuntime, false, true));
    expect(draftHook.result.current.current?.status).toBe("ready");

    vi.useFakeTimers();
    const t1 = new Date(Date.now() + 5_000).toISOString();
    const t2 = new Date(Date.now() + 10_000).toISOString();
    const reviewSpy = vi.spyOn(agentApi, "review")
      .mockResolvedValueOnce(makeReviewResponse({ valid_until: t1, review_id: "1".repeat(64) }))
      .mockResolvedValueOnce(makeReviewResponse({ valid_until: t2, review_id: "2".repeat(64) }));
    vi.spyOn(agentApi, "explainReview").mockResolvedValue({
      status: "answered", content: "RS is 86 vs 90 required.", history_receipt: "c".repeat(64),
    });

    const setupTarget: RegisteredReview = {
      id: "setup-prch", identity: "prch-lpb", label: "PRCH · Leader pullback",
      selection: { kind: "setup", conid: 501, timeframe: "1d", playbook_id: "lpb" },
    };
    const { result } = renderHook(() => useAgentReview(setupTarget, "paper", connectedRuntime, false, true));
    await act(async () => { await vi.advanceTimersByTimeAsync(220); });
    expect(result.current.current?.review_id).toBe("1".repeat(64));

    await act(async () => { await result.current.explain("Why did it miss?"); });
    expect(result.current.dialogue.messages.length).toBeGreaterThan(0);

    // Advance past 5s quote TTL: should silently revalidate without blanking current or clearing dialogue!
    await act(async () => { await vi.advanceTimersByTimeAsync(5_050); });
    expect(reviewSpy).toHaveBeenCalledTimes(2);
    expect(result.current.current?.review_id).toBe("2".repeat(64));
    expect(result.current.dialogue.messages.length).toBeGreaterThan(0);
  });

  it("restores per-ticker conversation threads within a session and streams NDJSON deltas", async () => {
    async function* fakeStream(): AsyncGenerator<AgentStreamChunk> {
      yield { type: "delta", delta: "PRCH holds " };
      yield { type: "delta", delta: "above 50d SMA." };
      yield {
        type: "done",
        reply: { status: "answered", content: "PRCH holds above 50d SMA.", history_receipt: "d".repeat(64) },
      };
    }
    vi.spyOn(agentApi, "turnStream").mockImplementation(() => fakeStream());

    const { result, rerender } = renderHook((sym: string) => useAgentDockConversation("paper-scope-stream", sym), {
      initialProps: "PRCH",
    });
    act(() => result.current.setMessage("How is PRCH?"));
    act(() => result.current.send(connection, { symbol: "PRCH" }, true));
    await waitFor(() => expect(result.current.thread[0]?.reply?.content).toBe("PRCH holds above 50d SMA."));

    rerender("NVDA");
    expect(result.current.thread).toEqual([]);

    rerender("PRCH");
    expect(result.current.thread[0]?.reply?.content).toBe("PRCH holds above 50d SMA.");
  });

  it("keeps DockComposer unlocked and falls back to workspace chat when setup review cannot explain", async () => {
    vi.spyOn(agentApi, "status").mockResolvedValue(connectedRuntime);
    vi.spyOn(agentApi, "review").mockResolvedValue(
      makeReviewResponse({ status: "unavailable", review_id: null, findings: [] }),
    );
    const turnSpy = vi.spyOn(agentApi, "turn").mockResolvedValue({
      status: "answered", content: "Answered via general chat.",
    });

    const unavailableSetup: RegisteredReview = {
      id: "setup-prch", identity: "prch-unavail", label: "PRCH · Setup",
      selection: { kind: "setup", conid: 501, timeframe: "1d" },
    };
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <AgentDock
            open={true} overlay={false} pinned={true} ticker="PRCH" brokerScope="paper"
            reviewTarget={unavailableSetup} onClearReview={vi.fn()}
            onClose={vi.fn()} onTogglePin={vi.fn()} onRestoreFocus={vi.fn()}
          />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await screen.findByText("OpenAI");
    const starter = await screen.findByRole("button", { name: /compare this stock/i });
    fireEvent.click(starter);
    const sendBtn = screen.getByRole("button", { name: "Send" });
    await waitFor(() => expect(sendBtn).not.toBeDisabled());

    const form = sendBtn.closest("form")!;
    const propsKey = Object.keys(form).find((k) => k.startsWith("__reactProps$"))!;
    act(() => {
      (form as unknown as Record<string, { onSubmit?: (e: unknown) => void }>)[propsKey].onSubmit?.({
        preventDefault() {},
        nativeEvent: { isTrusted: true },
      });
    });

    await waitFor(() => expect(turnSpy).toHaveBeenCalledTimes(1));
    expect(turnSpy.mock.calls[0][4]).toEqual({ symbol: "PRCH" });
  });

  it("omits rotated board snapshot_id for Leader/Watchlist rows and assigns default playbook on non-filtered rows", () => {
    const row = {
      candidate: { conid: 501, symbol: "PRCH", name: "Porch Group", fromLeaders: true, fromWatchlists: false, fromBroker: true },
      asCandidate: { conid: 501, symbol: "PRCH", name: "Porch Group" },
      status: "no_match",
      brokerFiltered: false,
      primaryPlaybook: null,
      matchedPlaybooks: [],
      nearMiss: { evaluation: { id: "lpb" }, failedCount: 1 },
      sectorEtf: "XLK",
      evidence: { evidence_ref: "ev_prch_00000000000000000000", filter_state: "verified" },
    } as unknown as Parameters<typeof setupReviewSelection>[1];

    const discovery = {
      connectionId: "conn-1",
      filters: { preset: "top_gainers", source: "all", hygiene: { limit: 25 } },
      metadataByConid: new Map([[501, { connectionId: "conn-1", snapshotId: "old-rotated-snap" }]]),
      selection: { selectedConid: 501, chosenPlaybook: null },
      board: { connection_id: "conn-1", preset_id: "top_gainers", state: "fresh", snapshot_id: "new-board-snap", rows: [] },
      sectors: [],
      activePlaybooks: ["lpb", "bo"],
      rankedVisibleRows: [row],
    } as unknown as Parameters<typeof setupReviewSelection>[0];

    const sel = setupReviewSelection(discovery, row);
    expect(sel.snapshot_id).toBeUndefined();
    expect(sel.playbook_id).toBe("lpb");
  });
});
