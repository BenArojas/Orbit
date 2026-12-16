import { act, renderHook } from "@testing-library/react";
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
    expect(remote).toHaveBeenCalledExactlyOnceWith("Why is this weaker?", runtime.settings.connection,
      target.selection, "review1", expect.any(AbortSignal));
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
