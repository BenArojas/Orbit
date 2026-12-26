import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { agentApi } from "@/services/agentApi";
import type { AgentStatus, AgentStreamChunk, ProviderSelection } from "@/types/agent";
import type { ThesisAlternativeSummary, ThesisBuilderCard } from "@/types/agentInlineCards";
import { AgentDock } from "../AgentDock";
import { ThesisPanel } from "./ThesisPanel";
import {
  defaultSelectedAlternatives,
  formatAlternativeHeadline,
  validateSelectedAlternatives,
  validateThesisInputs,
} from "./domain/thesisCardValidation";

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

const stage1Card: ThesisBuilderCard = {
  kind: "thesis_builder",
  id: "card-thesis-1",
  thread_id: "thread-thesis-1",
  interrupt_id: "intr-stage-1",
  state: "needs_input",
  notes: "Swinging NVDA off 50d SMA",
  symbol: "NVDA",
  horizon: "swing",
  risk_budget: null,
  entry_idea: "Pullback to 50d SMA",
  invalidation_idea: "Close below 129",
  missing_pieces: ["risk_budget"],
  warnings: ["NVDA reports earnings in 3 days."],
  market: null,
  alternatives: [],
  saved_plan_ids: [],
  saved_names: [],
};

const sampleAlternatives: ThesisAlternativeSummary[] = [
  {
    name: "Intraday",
    available: false,
    reason: "Outside opening range window.",
    targets: [],
  },
  {
    name: "Swing",
    available: true,
    instrument: "stock",
    quantity: 30,
    entry: "136.00",
    trigger: "135.95",
    stop: "129.50",
    targets: ["142.50", "149.00"],
    planned_risk: "195.00",
  },
  {
    name: "Options",
    available: true,
    instrument: "option",
    contract: "NVDA 20270115 $135 call",
    quantity: 1,
    entry: "4.10",
    targets: [],
    planned_risk: "195.00",
  },
];

const stage2Card: ThesisBuilderCard = {
  ...stage1Card,
  interrupt_id: "intr-stage-2",
  state: "select_alternatives",
  risk_budget: "200",
  missing_pieces: [],
  market: {
    bid: 135.8,
    ask: 135.9,
    market_data_type: "live",
    entry_data_eligible: true,
    typical_move: "4.80",
    max_risk: "250.00",
    daily_loss_limit: "500.00",
  },
  alternatives: sampleAlternatives,
};

function clickTrusted(element: HTMLElement) {
  const propsKey = Object.keys(element).find((k) => k.startsWith("__reactProps$"))!;
  act(() => {
    (element as unknown as Record<string, { onClick?: (e: unknown) => void }>)[propsKey].onClick?.({
      preventDefault() {},
      nativeEvent: { isTrusted: true },
    });
  });
}

function submitTrustedForm(form: HTMLFormElement) {
  const propsKey = Object.keys(form).find((k) => k.startsWith("__reactProps$"))!;
  act(() => {
    (form as unknown as Record<string, { onSubmit?: (e: unknown) => void }>)[propsKey].onSubmit?.({
      preventDefault() {},
      nativeEvent: { isTrusted: true },
    });
  });
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("thesisCardValidation pure helpers", () => {
  it("validates thesis inputs, default selections, and alternative headlines", () => {
    expect(validateThesisInputs({ symbol: "bad!", horizon: "swing", riskBudget: "200" }).ok).toBe(false);
    expect(validateThesisInputs({ symbol: "nvda", horizon: "swing", riskBudget: "300" }, "250")).toEqual({
      ok: false,
      error: "Risk budget exceeds your $250 maximum risk guardrail.",
    });
    expect(validateThesisInputs({ symbol: " nvda ", horizon: "swing", riskBudget: "200" }, "250")).toEqual({
      ok: true,
      symbol: "NVDA",
      horizon: "swing",
      risk_budget: "200",
    });

    expect(defaultSelectedAlternatives(sampleAlternatives, "swing")).toEqual(["Swing"]);
    expect(defaultSelectedAlternatives(sampleAlternatives, "intraday")).toEqual(["Swing", "Options"]);
    expect(validateSelectedAlternatives([], sampleAlternatives).ok).toBe(false);
    expect(validateSelectedAlternatives(["Swing", "Intraday"], sampleAlternatives)).toEqual({
      ok: true,
      selected: ["Swing"],
    });
    expect(formatAlternativeHeadline(sampleAlternatives[1])).toContain("30 shares");
    expect(formatAlternativeHeadline(sampleAlternatives[2])).toContain("1 contract");
  });
});

describe("AgentDock conversational thesis-to-plan builder", () => {
  it("progresses from needs_input -> select_alternatives -> confirmed with selective draft saving", async () => {
    async function* startStream(): AsyncGenerator<AgentStreamChunk> {
      yield { type: "card", id: stage1Card.id, card: stage1Card };
      yield {
        type: "done",
        reply: { status: "awaiting_confirmation", content: "Add your risk budget above.", thread_id: stage1Card.thread_id, interrupt_id: stage1Card.interrupt_id },
      };
    }

    async function* buildStream(): AsyncGenerator<AgentStreamChunk> {
      yield { type: "card", id: stage2Card.id, card: stage2Card };
      yield {
        type: "done",
        reply: { status: "awaiting_confirmation", content: "Choose which draft(s) to save.", thread_id: stage2Card.thread_id, interrupt_id: stage2Card.interrupt_id },
      };
    }

    async function* confirmStream(): AsyncGenerator<AgentStreamChunk> {
      yield {
        type: "card",
        id: stage2Card.id,
        card: { ...stage2Card, state: "confirmed", interrupt_id: null, saved_plan_ids: ["plan-swing-1"], saved_names: ["Swing"] },
      };
      yield { type: "delta", delta: "Saved 1 local draft for NVDA (Swing). Nothing was sent to IBKR." };
      yield { type: "done", reply: { status: "answered", content: "Saved 1 local draft for NVDA (Swing). Nothing was sent to IBKR." } };
    }

    vi.spyOn(agentApi, "status").mockResolvedValue(connectedRuntime);
    vi.spyOn(agentApi, "turnStream").mockImplementation(() => startStream());
    const resumeSpy = vi.spyOn(agentApi, "resumeTurnStream")
      .mockImplementationOnce(() => buildStream())
      .mockImplementationOnce(() => confirmStream());

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(["agent", "status"], connectedRuntime);
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <AgentDock
            open overlay={false} pinned={false} ticker="NVDA" brokerScope="paper:thesis-flow"
            onClearReview={vi.fn()} onClose={vi.fn()} onTogglePin={vi.fn()} onRestoreFocus={vi.fn()}
          />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await screen.findByText("OpenAI");
    fireEvent.click(await screen.findByRole("button", { name: /check the trend/i }));
    const sendBtn = screen.getByRole("button", { name: "Send" });
    await waitFor(() => expect(sendBtn).not.toBeDisabled());
    submitTrustedForm(sendBtn.closest("form")!);

    // Stage 1: needs_input with earnings warning
    await screen.findByText("Details needed");
    expect(screen.getByText("NVDA reports earnings in 3 days.")).toBeTruthy();

    fireEvent.change(screen.getByLabelText("Risk budget ($)"), { target: { value: "200" } });
    const buildBtn = screen.getByRole("button", { name: "Build 3 alternatives" });
    const buildForm = buildBtn.closest("form")!;
    fireEvent.submit(buildForm);
    expect(resumeSpy).not.toHaveBeenCalled();

    submitTrustedForm(buildForm);
    await screen.findByText("Choose drafts");
    expect(screen.getByText("Outside opening range window.")).toBeTruthy();
    const swingCheckbox = screen.getByRole("checkbox", { name: /Swing/i }) as HTMLInputElement;
    const optionsCheckbox = screen.getByRole("checkbox", { name: /Options/i }) as HTMLInputElement;
    expect(swingCheckbox.checked).toBe(true);
    expect(optionsCheckbox.checked).toBe(false);

    const saveBtn = screen.getByRole("button", { name: "Save selected drafts" });
    submitTrustedForm(saveBtn.closest("form")!);
    await screen.findByText("Saved 1 draft");
    expect(screen.getByRole("link", { name: "Open Plans" })).toBeTruthy();
    expect(resumeSpy).toHaveBeenNthCalledWith(2, {
      thread_id: "thread-thesis-1",
      interrupt_id: "intr-stage-2",
      decision: "confirm",
      graph_kind: "thesis",
      alert_edits: undefined,
      draft_edits: undefined,
      thesis_edits: { action: "confirm_selection", selected_alternatives: ["Swing"] },
    });
  });

  it("keeps Stage 1 mounted during revise -> resubmit and preserves user selection across save retry", async () => {
    let releaseRebuild!: () => void;
    const rebuildGate = new Promise<void>((resolve) => { releaseRebuild = resolve; });

    async function* startSelectStream(): AsyncGenerator<AgentStreamChunk> {
      yield { type: "card", id: stage2Card.id, card: stage2Card };
      yield { type: "done", reply: { status: "awaiting_confirmation", content: "Choose drafts.", thread_id: stage2Card.thread_id, interrupt_id: stage2Card.interrupt_id } };
    }

    async function* saveErrorStream(): AsyncGenerator<AgentStreamChunk> {
      yield {
        type: "card",
        id: stage2Card.id,
        card: { ...stage2Card, state: "select_alternatives", interrupt_id: "intr-stage-2-retry", error_message: "Temporary DB lock." },
      };
      yield { type: "done", reply: { status: "awaiting_confirmation", content: "Temporary DB lock." } };
    }

    async function* reviseStream(): AsyncGenerator<AgentStreamChunk> {
      // Even if a backend omits clearing alternatives, the card must stay on inputs during resubmit!
      yield {
        type: "card",
        id: stage2Card.id,
        card: { ...stage2Card, state: "needs_input", interrupt_id: "intr-revise-1" },
      };
      yield { type: "done", reply: { status: "awaiting_confirmation", content: "Update inputs." } };
    }

    async function* rebuildStream(): AsyncGenerator<AgentStreamChunk> {
      await rebuildGate;
      yield { type: "card", id: stage2Card.id, card: { ...stage2Card, interrupt_id: "intr-stage-2-new" } };
      yield { type: "done", reply: { status: "awaiting_confirmation", content: "Rebuilt drafts." } };
    }

    vi.spyOn(agentApi, "status").mockResolvedValue(connectedRuntime);
    vi.spyOn(agentApi, "turnStream").mockImplementation(() => startSelectStream());
    vi.spyOn(agentApi, "resumeTurnStream")
      .mockImplementationOnce(() => saveErrorStream())
      .mockImplementationOnce(() => reviseStream())
      .mockImplementationOnce(() => rebuildStream());

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(["agent", "status"], connectedRuntime);
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <AgentDock
            open overlay={false} pinned={false} ticker="NVDA" brokerScope="paper:thesis-p0-regressions"
            onClearReview={vi.fn()} onClose={vi.fn()} onTogglePin={vi.fn()} onRestoreFocus={vi.fn()}
          />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await screen.findByText("OpenAI");
    fireEvent.click(await screen.findByRole("button", { name: /check the trend/i }));
    const sendBtn = screen.getByRole("button", { name: "Send" });
    await waitFor(() => expect(sendBtn).not.toBeDisabled());
    submitTrustedForm(sendBtn.closest("form")!);

    await screen.findByText("Choose drafts");
    const optionsCheckbox = screen.getByRole("checkbox", { name: /Options/i }) as HTMLInputElement;
    fireEvent.click(optionsCheckbox);
    expect(optionsCheckbox.checked).toBe(true);

    // P0 #2 regression: save error with new interrupt_id must NOT reset Options checkbox!
    submitTrustedForm(screen.getByRole("button", { name: "Save selected drafts" }).closest("form")!);
    await screen.findByText("Temporary DB lock.");
    expect((screen.getByRole("checkbox", { name: /Options/i }) as HTMLInputElement).checked).toBe(true);

    // P0 #1 regression: Change inputs -> resubmit must NOT flash old select stage while submitting!
    clickTrusted(screen.getByRole("button", { name: "Change inputs" }));
    await screen.findByText("Details needed");
    submitTrustedForm(screen.getByRole("button", { name: "Build 3 alternatives" }).closest("form")!);
    await screen.findByText("Working…");
    expect(screen.queryByRole("button", { name: "Save selected drafts" })).toBeNull();
    expect(screen.getByLabelText("Risk budget ($)")).toBeTruthy();

    act(() => releaseRebuild());
    await screen.findByText("Choose drafts");
  });

  it("hands off notes from ThesisPanel to AgentDock via Draft in AgentDock", () => {
    const onBuildInDock = vi.fn();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(["agent", "status"], connectedRuntime);
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <ThesisPanel
            notes="NVDA swing pullback risk $200"
            onNotesChange={vi.fn()}
            onBuildInDock={onBuildInDock}
          />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Draft in AgentDock" }));
    expect(onBuildInDock).toHaveBeenCalledWith("NVDA swing pullback risk $200", "NVDA");
  });
});
