import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { agentApi } from "@/services/agentApi";
import type { AgentStatus } from "@/types/agent";
import type { RegisteredReview, ReviewResponse, ReviewSnapshot } from "@/types/agentReview";
import { useAgentReview } from "./useAgentReview";

const runtime: AgentStatus = {
  settings: {
    connection: { provider: "openai", model: null, custom_images: false, custom_tools: false },
    share_positions: false, memory_level: 0,
  },
  credential: "configured",
  credentials: { openai: "configured", openrouter: "missing", vercel: "missing" },
  supports_images: false, supports_tools: false, memory: null, cli_available: false,
};
const target: RegisteredReview = {
  id: "chart-context", identity: "first", label: "Chart",
  selection: { kind: "chart", conid: 10, timeframe: "1d" },
};

function response(changes: Partial<ReviewSnapshot> = {}): ReviewResponse {
  return {
    status: "local_only", content: "", target_label: "Chart", checks: [], shared_positions: false, used_memory: false,
    review: { label: "Chart", status: "ready", findings: [], observed_at: null, valid_until: null, review_id: "review1", ...changes },
  };
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe("local Agent review", () => {
  it("coalesces a foreground explanation and ignores its result on an account switch", async () => {
    vi.spyOn(agentApi, "review").mockResolvedValue(response());
    let finish!: (reply: Awaited<ReturnType<typeof agentApi.explainReview>>) => void;
    const remote = vi.spyOn(agentApi, "explainReview").mockImplementation(() => new Promise((resolve) => { finish = resolve; }));
    const { result, rerender } = renderHook(({ broker }) => useAgentReview(target, broker, runtime, false),
      { initialProps: { broker: "paper" } });

    expect(remote).not.toHaveBeenCalled();
    await act(async () => { await result.current.run(); });
    expect(remote).not.toHaveBeenCalled();
    act(() => {
      void result.current.explain("Why is this weaker?");
      void result.current.explain("Why is this weaker?");
    });
    await waitFor(() => expect(remote).toHaveBeenCalledExactlyOnceWith("Why is this weaker?", runtime.settings.connection,
      target.selection, "review1", expect.any(AbortSignal), [], undefined));
    rerender({ broker: "live" });
    expect(remote.mock.calls[0][4].aborted).toBe(true);
    await act(async () => { finish({ status: "answered", content: "Earlier answer" }); });
    expect(result.current.explanation).toBeUndefined();
    expect(result.current.current).toBeUndefined();
    rerender({ broker: "paper" });
    expect(result.current.current).toBeUndefined();
    expect(result.current.pending).toBeUndefined();
  });

  it("refreshes expired insufficient evidence locally without a provider request", async () => {
    vi.useFakeTimers();
    const deadline = new Date(Date.now() + 2_000).toISOString();
    const secondDeadline = new Date(Date.now() + 4_000).toISOString();
    const local = vi.spyOn(agentApi, "review")
      .mockResolvedValueOnce(response({ status: "insufficient", review_id: null, valid_until: deadline }))
      .mockResolvedValueOnce(response({
        label: "Earlier completed bars", status: "insufficient", review_id: null, valid_until: secondDeadline,
      }));
    const remote = vi.spyOn(agentApi, "explainReview");
    const { result } = renderHook(() => useAgentReview(target, "paper", runtime, false));

    await act(async () => { await result.current.run(); });
    expect(result.current.canExplain).toBe(false);
    await act(async () => { await vi.advanceTimersByTimeAsync(2_010); });
    expect(local).toHaveBeenCalledTimes(2);
    expect(result.current.current?.label).toBe("Earlier completed bars");
    await act(async () => { await vi.advanceTimersByTimeAsync(2_010); });
    expect(result.current.current).toBeUndefined();
    expect(local).toHaveBeenCalledTimes(2);
    expect(remote).not.toHaveBeenCalled();
  });
});

it("checks only the settled open selection locally and never sends it automatically", async () => {
  vi.useFakeTimers();
  const local = vi.spyOn(agentApi, "review").mockResolvedValue(response());
  const remote = vi.spyOn(agentApi, "explainReview");
  const { rerender, result } = renderHook(({ open, identity }: { open: boolean; identity: string }) =>
    useAgentReview({ ...target, identity }, "paper", runtime, !open, open),
    { initialProps: { open: false, identity: "first" } });
  await act(async () => vi.advanceTimersByTimeAsync(500));
  expect(local).not.toHaveBeenCalled();
  rerender({ open: true, identity: "first" });
  rerender({ open: true, identity: "second" });
  await act(async () => vi.advanceTimersByTimeAsync(500));
  expect(local).toHaveBeenCalledOnce();
  expect(result.current.canExplain).toBe(true);
  rerender({ open: true, identity: "third" });
  await act(async () => { await result.current.run(); });
  await act(async () => vi.advanceTimersByTimeAsync(500));
  expect(local).toHaveBeenCalledTimes(2);
  expect(remote).not.toHaveBeenCalled();
});

it("continues only the current verified review and clears the earlier dialogue on refresh", async () => {
  vi.spyOn(agentApi, "review").mockResolvedValue(response());
  const receipt = "a".repeat(64);
  const send = vi.spyOn(agentApi, "explainReview").mockResolvedValue({
    status: "answered", content: "Missing data", history_receipt: receipt,
  });
  const { result } = renderHook(() => useAgentReview(target, "paper", runtime, false));
  await act(async () => { await result.current.run(); });
  await act(async () => { await result.current.explain("What changed?"); });
  await waitFor(() => expect(result.current.explanation?.content).toBe("Missing data"));
  await act(async () => { await result.current.explain("Why?"); });
  expect(send.mock.calls[1][5]).toEqual([{ question: "What changed?", answer: "Missing data", receipt }]);
  await act(async () => { await result.current.run(); });
  expect(result.current.dialogue.messages).toHaveLength(0);
  await act(async () => { await result.current.explain("Try again", false); });
  expect(send.mock.calls[2][5]).toBeUndefined();
  expect(send).toHaveBeenCalledTimes(3);
});
