import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { agentApi } from "@/services/agentApi";
import type { AgentStatus, AgentStreamChunk, ProviderSelection } from "@/types/agent";
import type { HitlAlertCard, HitlDraftCard } from "@/types/agentInlineCards";
import { AgentDock } from "../AgentDock";
import { validateAlertEdits, validateDraftEdits } from "./domain/hitlCardValidation";
import { chatHistory } from "./domain/orbitMessages";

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

const pendingAlertCard: HitlAlertCard = {
  kind: "hitl_alert",
  id: "card-hitl-alert-1",
  thread_id: "thread-alert-1",
  interrupt_id: "intr-alert-1",
  state: "pending_confirm",
  symbol: "NVDA",
  conid: 101,
  name: "NVDA above $135.50",
  price: 135.5,
  direction: "crosses_above",
};

const pendingDraftCard: HitlDraftCard = {
  kind: "hitl_draft",
  id: "card-hitl-draft-1",
  thread_id: "thread-draft-1",
  interrupt_id: "intr-draft-1",
  state: "pending_confirm",
  symbol: "NVDA",
  conid: 101,
  horizon: "swing",
  playbook: "bo",
  risk_budget: "150",
  trigger: "136.00",
  entry: "136.05",
  stop: "131.00",
  targets: ["141.10", "146.15"],
  quantity: 29,
  planned_risk: "146.45",
  max_risk: "250.00",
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

describe("hitlCardValidation pure helpers", () => {
  it("validates alert and draft edits including stop/entry and max risk guardrails", () => {
    expect(validateAlertEdits({ name: "", price: "100", direction: "crosses_above" }).ok).toBe(false);
    expect(validateAlertEdits({ name: "NVDA alert", price: "-5", direction: "crosses_above" }).ok).toBe(false);
    expect(validateAlertEdits({ name: " NVDA alert ", price: "135.5", direction: "crosses_below" })).toEqual({
      ok: true,
      edits: { name: "NVDA alert", price: 135.5, direction: "crosses_below" },
    });

    const badStop = validateDraftEdits(
      { horizon: "swing", riskBudget: "150", trigger: "136", entry: "136", stop: "136.5", targetsText: "142" },
      "250",
    );
    expect(badStop).toEqual({ ok: false, error: "Stop must be below entry." });

    const overMax = validateDraftEdits(
      { horizon: "swing", riskBudget: "300", trigger: "136", entry: "136", stop: "131", targetsText: "142" },
      "250",
    );
    expect(overMax).toEqual({ ok: false, error: "Risk budget exceeds your $250 maximum risk guardrail." });

    const okDraft = validateDraftEdits(
      { horizon: "intraday", riskBudget: "120", trigger: "136", entry: "136.05", stop: "131", targetsText: "141.1, 146.15" },
      "250",
    );
    expect(okDraft).toEqual({
      ok: true,
      edits: {
        horizon: "intraday",
        risk_budget: "120",
        trigger: "136",
        entry: "136.05",
        stop: "131",
        targets: ["141.1", "146.15"],
      },
    });
  });

  it("excludes awaiting_confirmation turns from untrusted chatHistory", () => {
    const history = chatHistory([
      { id: "u1", role: "user", parts: [{ type: "text", text: "Set alert" }], metadata: { workspace: { symbol: "NVDA" }, includeHistory: true } },
      { id: "a1", role: "assistant", parts: [{ type: "data-card", id: pendingAlertCard.id, data: pendingAlertCard }, { type: "text", text: "Confirm above." }], metadata: { status: "awaiting_confirmation" } },
    ], { symbol: "NVDA" });
    expect(history).toEqual([]);
  });
});

describe("AgentDock HITL pause-and-confirm cards", () => {
  it("streams a pending alert card, blocks untrusted clicks, and updates in place on trusted Confirm with edits", async () => {
    async function* proposeStream(): AsyncGenerator<AgentStreamChunk> {
      yield { type: "card", id: pendingAlertCard.id, card: pendingAlertCard };
      yield {
        type: "done",
        reply: { status: "awaiting_confirmation", content: "Review and confirm the NVDA price alert above.", thread_id: pendingAlertCard.thread_id, interrupt_id: pendingAlertCard.interrupt_id },
      };
    }

    async function* resumeStream(): AsyncGenerator<AgentStreamChunk> {
      yield {
        type: "card",
        id: pendingAlertCard.id,
        card: { ...pendingAlertCard, state: "confirmed", price: 136.25, saved_rule_id: 42, interrupt_id: null },
      };
      yield { type: "delta", delta: "Created local price alert #42." };
      yield { type: "done", reply: { status: "answered", content: "Created local price alert #42." } };
    }

    vi.spyOn(agentApi, "status").mockResolvedValue(connectedRuntime);
    vi.spyOn(agentApi, "turnStream").mockImplementation(() => proposeStream());
    const resumeSpy = vi.spyOn(agentApi, "resumeTurnStream").mockImplementation(() => resumeStream());

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(["agent", "status"], connectedRuntime);
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <AgentDock
            open overlay={false} pinned={false} ticker="NVDA" brokerScope="paper:hitl-alert"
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

    await screen.findByText("Confirm required");
    const priceInput = screen.getByLabelText("Price ($)") as HTMLInputElement;
    fireEvent.change(priceInput, { target: { value: "136.25" } });

    const confirmBtn = screen.getByRole("button", { name: "Create local alert" });
    const cardForm = confirmBtn.closest("form")!;
    // Untrusted form submit must be ignored.
    fireEvent.submit(cardForm);
    expect(resumeSpy).not.toHaveBeenCalled();

    // Trusted submit sends edits, preserves original text, and appends confirmation reply in place.
    submitTrustedForm(cardForm);
    await screen.findByText("Alert #42 saved");
    expect(resumeSpy).toHaveBeenCalledWith({
      thread_id: "thread-alert-1",
      interrupt_id: "intr-alert-1",
      decision: "confirm",
      alert_edits: { name: "NVDA above $135.50", price: 136.25, direction: "crosses_above" },
      draft_edits: undefined,
    });
    expect(screen.getByText("Review and confirm the NVDA price alert above.")).toBeTruthy();
    expect(screen.getByText("Created local price alert #42.")).toBeTruthy();
  });

  it("does not duplicate guardrail error text into assistant prose on server retry", async () => {
    async function* proposeStream(): AsyncGenerator<AgentStreamChunk> {
      yield { type: "card", id: pendingDraftCard.id, card: pendingDraftCard };
      yield {
        type: "done",
        reply: { status: "awaiting_confirmation", content: "Review the NVDA draft above.", thread_id: pendingDraftCard.thread_id, interrupt_id: pendingDraftCard.interrupt_id },
      };
    }

    async function* retryStream(): AsyncGenerator<AgentStreamChunk> {
      yield {
        type: "card",
        id: pendingDraftCard.id,
        card: { ...pendingDraftCard, state: "pending_confirm", interrupt_id: "intr-draft-2", error_message: "Server risk limit exceeded." },
      };
      yield { type: "done", reply: { status: "awaiting_confirmation", content: "Server risk limit exceeded." } };
    }

    vi.spyOn(agentApi, "status").mockResolvedValue(connectedRuntime);
    vi.spyOn(agentApi, "turnStream").mockImplementation(() => proposeStream());
    vi.spyOn(agentApi, "resumeTurnStream").mockImplementation(() => retryStream());

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(["agent", "status"], connectedRuntime);
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <AgentDock
            open overlay={false} pinned={false} ticker="NVDA" brokerScope="paper:hitl-retry"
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

    await screen.findByText("Proposed — recalculated on save");
    const saveBtn = screen.getByRole("button", { name: "Save local draft" });
    submitTrustedForm(saveBtn.closest("form")!);

    await screen.findByText("Server risk limit exceeded.");
    expect(screen.getAllByText("Server risk limit exceeded.")).toHaveLength(1);
    expect(screen.getByText("Review the NVDA draft above.")).toBeTruthy();
  });

  it("streams a pending draft card and transitions in place on trusted Cancel", async () => {
    async function* proposeStream(): AsyncGenerator<AgentStreamChunk> {
      yield { type: "card", id: pendingDraftCard.id, card: pendingDraftCard };
      yield {
        type: "done",
        reply: { status: "awaiting_confirmation", content: "Review and confirm the NVDA local plan draft above.", thread_id: pendingDraftCard.thread_id, interrupt_id: pendingDraftCard.interrupt_id },
      };
    }

    async function* cancelStream(): AsyncGenerator<AgentStreamChunk> {
      yield { type: "card", id: pendingDraftCard.id, card: { ...pendingDraftCard, state: "cancelled", interrupt_id: null } };
      yield { type: "delta", delta: "Cancelled NVDA proposal. Nothing was saved." };
      yield { type: "done", reply: { status: "answered", content: "Cancelled NVDA proposal. Nothing was saved." } };
    }

    vi.spyOn(agentApi, "status").mockResolvedValue(connectedRuntime);
    vi.spyOn(agentApi, "turnStream").mockImplementation(() => proposeStream());
    const resumeSpy = vi.spyOn(agentApi, "resumeTurnStream").mockImplementation(() => cancelStream());

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(["agent", "status"], connectedRuntime);
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <AgentDock
            open overlay={false} pinned={false} ticker="NVDA" brokerScope="paper:hitl-draft"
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

    await screen.findByText("Saves a local draft only — nothing is sent to IBKR.");
    clickTrusted(screen.getByRole("button", { name: "Cancel" }));

    await screen.findByText("Cancelled");
    expect(resumeSpy).toHaveBeenCalledWith({
      thread_id: "thread-draft-1",
      interrupt_id: "intr-draft-1",
      decision: "cancel",
      alert_edits: undefined,
      draft_edits: undefined,
    });
  });
});
