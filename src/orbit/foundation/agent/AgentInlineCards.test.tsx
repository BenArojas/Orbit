import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { agentApi } from "@/services/agentApi";
import { agentStreamToUiChunks } from "@/services/agentStreamClient";
import type { AgentStatus, AgentStreamChunk, ProviderSelection } from "@/types/agent";
import type {
  MarketQuoteCard,
  PlaybookEvaluationCard,
  TickerTechnicalsCard,
} from "@/types/agentInlineCards";
import { AgentDock } from "../AgentDock";
import {
  buildQuoteCardTiles,
  buildTechnicalsCardTiles,
  countPassingRules,
  formatRuleValue,
  playbookDisplayName,
} from "./domain/inlineCardMetrics";
import { chatHistory } from "./domain/orbitMessages";
import { useAgentDockConversation } from "./useAgentDockConversation";

const connection: ProviderSelection = {
  provider: "openai",
  model: null,
  custom_images: false,
  custom_tools: false,
};

const connectedRuntime: AgentStatus = {
  settings: { connection, share_positions: false, memory_level: 1 },
  credential: "configured",
  credentials: { openai: "configured", openrouter: "missing", vercel: "missing" },
  supports_images: false,
  supports_tools: true,
  memory: [],
  cli_available: false,
};

const sampleQuote: MarketQuoteCard = {
  kind: "market_quote",
  id: "card-0-market_quote-NVDA",
  symbol: "NVDA",
  status: "available",
  bid: 135.1,
  ask: 135.2,
  market_data_type: "live",
  entry_data_eligible: true,
  freshness: "fresh",
};

const sampleTechnicals: TickerTechnicalsCard = {
  kind: "ticker_technicals",
  id: "card-1-ticker_technicals-NVDA",
  symbol: "NVDA",
  status: "available",
  daily_as_of: "2026-12-24",
  last_close: 136.4,
  sma_20: 133.2,
  sma_50: 129.8,
  sma_200: 118.5,
  adr_20d_pct: 4.15,
  sector_etf: "SMH",
  rs_percentile: 92,
  market_posture: "healthy",
  earnings_days: 4,
};

const samplePlaybooks: PlaybookEvaluationCard = {
  kind: "playbook_evaluation",
  id: "card-2-playbook_evaluation-NVDA",
  symbol: "NVDA",
  status: "available",
  daily_as_of: "2026-12-24",
  market_posture: "healthy",
  rs_percentile: 92,
  playbooks: [
    {
      id: "lpb",
      match: false,
      near_miss: true,
      rules: [
        { rule: "Above 50d SMA", observed: 136.4, required: ">= 129.8", passed: true },
        { rule: "Published RS", observed: 86, required: ">= 90", passed: false },
      ],
    },
  ],
};

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("inlineCardMetrics domain helpers", () => {
  it("formats quote and technicals tiles and handles unavailable states", () => {
    const quoteTiles = buildQuoteCardTiles(sampleQuote);
    expect(quoteTiles.map((t) => t.id)).toEqual(["bid", "ask", "spread", "data"]);
    expect(quoteTiles[0].value).toBe("$135.10");
    expect(quoteTiles[2].value).toBe("$0.10 (0.07%)");
    expect(quoteTiles[3]).toMatchObject({ value: "Live", tone: "up" });

    expect(buildQuoteCardTiles({ ...sampleQuote, status: "unavailable", bid: null, ask: null })).toEqual([]);

    const techTiles = buildTechnicalsCardTiles(sampleTechnicals);
    expect(techTiles.find((t) => t.id === "sma-20-50")).toMatchObject({ value: "$133.20 / $129.80", tone: "up" });
    expect(techTiles.find((t) => t.id === "rs-rank")).toMatchObject({ value: "92", tone: "up" });
    expect(buildTechnicalsCardTiles({ ...sampleTechnicals, status: "unavailable" })).toEqual([]);
  });

  it("maps playbook names, passing counts, and scalar rule values", () => {
    expect(playbookDisplayName("lpb")).toBe("Leader Pullback");
    expect(playbookDisplayName("custom")).toBe("CUSTOM");
    expect(countPassingRules(samplePlaybooks.playbooks[0])).toEqual({ passed: 1, total: 2 });
    expect(formatRuleValue(null)).toBe("—");
    expect(formatRuleValue(true)).toBe("Yes");
    expect(formatRuleValue(86)).toBe("86");
  });
});

describe("agentStreamToUiChunks inline card & progress translation", () => {
  it("translates progress as transient data-progress and cards as id-keyed data-card before text", async () => {
    async function* chunks(): AsyncGenerator<AgentStreamChunk> {
      yield {
        type: "progress",
        id: "tool-0-market_quote-NVDA",
        progress: { id: "tool-0-market_quote-NVDA", tool: "market_quote", symbol: "NVDA", label: "Fetching NVDA quote…", state: "running" },
      };
      yield { type: "card", id: sampleQuote.id, card: sampleQuote };
      yield { type: "delta", delta: "NVDA quote is live." };
      yield { type: "done", reply: { status: "answered", content: "NVDA quote is live.", history_receipt: "a".repeat(64) } };
    }

    const reader = agentStreamToUiChunks(chunks(), { unavailableContent: "Unavailable" }).getReader();
    const emitted = [];
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      emitted.push(value);
    }

    expect(emitted.map((c) => c.type)).toEqual([
      "start",
      "data-progress",
      "data-card",
      "text-start",
      "text-delta",
      "text-end",
      "finish",
    ]);
    expect(emitted[1]).toMatchObject({ type: "data-progress", transient: true });
    expect(emitted[2]).toMatchObject({ type: "data-card", id: sampleQuote.id });
  });
});

describe("AgentDock dynamic inline cards and transient progress", () => {
  it("persists cards across ticker switches, updates cards in place by id, and keeps chatHistory text-only", async () => {
    async function* streamWithUpdate(): AsyncGenerator<AgentStreamChunk> {
      yield { type: "card", id: sampleQuote.id, card: { ...sampleQuote, bid: 135.0, ask: 135.1 } };
      yield { type: "card", id: sampleQuote.id, card: sampleQuote };
      yield { type: "delta", delta: "Quote refreshed." };
      yield { type: "done", reply: { status: "answered", content: "Quote refreshed.", history_receipt: "b".repeat(64) } };
    }
    vi.spyOn(agentApi, "turnStream").mockImplementation(() => streamWithUpdate());

    const { result, rerender } = renderHook((sym: string) => useAgentDockConversation("cards-scope-1", sym), {
      initialProps: "NVDA",
    });

    act(() => result.current.setMessage("Check NVDA quote"));
    act(() => result.current.send(connection, { symbol: "NVDA" }, true));

    await waitFor(() => expect(result.current.thread[0]?.reply?.status).toBe("answered"));
    expect(result.current.thread[0].cards).toHaveLength(1);
    expect(result.current.thread[0].cards?.[0]).toMatchObject({ kind: "market_quote", bid: 135.1 });
    expect(result.current.progress).toBeNull();

    const history = chatHistory(result.current.messages, { symbol: "NVDA" });
    expect(history).toEqual([{ question: "Check NVDA quote", answer: "Quote refreshed.", receipt: "b".repeat(64) }]);

    rerender("AMD");
    expect(result.current.thread).toEqual([]);
    rerender("NVDA");
    expect(result.current.thread[0].cards).toHaveLength(1);
  });

  it("shows transient progress pill mid-stream, renders cards, expands playbook rules, and drafts follow-up without sending", async () => {
    let releaseStream!: () => void;
    const gate = new Promise<void>((resolve) => { releaseStream = resolve; });

    async function* controlledStream(): AsyncGenerator<AgentStreamChunk> {
      yield {
        type: "progress",
        id: "tool-0-ticker_technicals-NVDA",
        progress: { id: "tool-0-ticker_technicals-NVDA", tool: "ticker_technicals", symbol: "NVDA", label: "Reading NVDA technicals…", state: "running" },
      };
      await gate;
      yield { type: "card", id: sampleTechnicals.id, card: sampleTechnicals };
      yield { type: "card", id: samplePlaybooks.id, card: samplePlaybooks };
      yield {
        type: "progress",
        id: "tool-0-ticker_technicals-NVDA",
        progress: { id: "tool-0-ticker_technicals-NVDA", tool: "ticker_technicals", symbol: "NVDA", label: "Read NVDA technicals", state: "done" },
      };
      yield { type: "delta", delta: "NVDA is a near miss on Leader Pullback." };
      yield {
        type: "done",
        reply: { status: "answered", content: "NVDA is a near miss on Leader Pullback.", history_receipt: "c".repeat(64) },
      };
    }

    const streamSpy = vi.spyOn(agentApi, "turnStream").mockImplementation(() => controlledStream());
    vi.spyOn(agentApi, "status").mockResolvedValue(connectedRuntime);

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(["agent", "status"], connectedRuntime);
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <AgentDock
            open
            overlay={false}
            pinned={false}
            ticker="NVDA"
            brokerScope="paper:inline-ui"
            onClearReview={vi.fn()}
            onClose={vi.fn()}
            onTogglePin={vi.fn()}
            onRestoreFocus={vi.fn()}
          />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await screen.findByText("OpenAI");
    fireEvent.click(await screen.findByRole("button", { name: /check the trend/i }));
    const input = screen.getByRole("textbox", { name: "Message the agent" }) as HTMLTextAreaElement;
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

    await screen.findByText("Reading NVDA technicals…");
    act(() => releaseStream());

    await screen.findByText("NVDA is a near miss on Leader Pullback.");
    expect(screen.queryByText("Reading NVDA technicals…")).toBeNull();
    expect(screen.getByText("Earnings in 4d")).toBeTruthy();
    expect(screen.getByText("Leader Pullback")).toBeTruthy();

    fireEvent.click(screen.getByText("Leader Pullback"));
    expect(screen.getByText("Published RS")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Get quote" }));
    expect(input.value).toBe("Check NVDA quote");
    expect(streamSpy).toHaveBeenCalledTimes(1);
  });
});
