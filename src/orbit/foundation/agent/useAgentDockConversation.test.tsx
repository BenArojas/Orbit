import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { agentApi } from "@/services/agentApi";
import type { AgentReply, ProviderSelection } from "@/types/agent";
import { useAgentDockConversation } from "./useAgentDockConversation";

const provider: ProviderSelection = { provider: "openai", model: null, custom_images: false, custom_tools: false };
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("prevents duplicate calls and isolates a new conversation from late replies", async () => {
  let finish!: (reply: AgentReply) => void;
  const turn = vi.spyOn(agentApi, "turn")
    .mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }))
    .mockResolvedValue({ status: "answered", content: "Current" });
  const client = new QueryClient();
  const { result, rerender } = renderHook(useAgentDockConversation, {
    initialProps: "paper",
    wrapper: ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>,
  });
  act(() => result.current.setMessage("Old"));
  act(() => { result.current.send(provider); result.current.send(provider); });
  await waitFor(() => expect(turn).toHaveBeenCalledTimes(1));
  rerender("new-session");
  expect(turn.mock.calls[0][3]?.aborted).toBe(true);
  expect(result.current.thread).toEqual([]);
  act(() => result.current.setMessage("New"));
  act(() => result.current.send(provider));
  await waitFor(() => expect(result.current.thread[0]?.reply?.content).toBe("Current"));
  await act(async () => finish({ status: "answered", content: "Old" }));
  expect(result.current.thread.map(item => item.reply?.content)).toEqual(["Current"]);
  rerender("paper");
  expect(result.current.thread).toEqual([]);
});

it("keeps unsent text editable but removes old answers when changing symbols or starting over", async () => {
  const turn = vi.spyOn(agentApi, "turn").mockResolvedValue({
    status: "answered", content: "Earlier answer", history_receipt: "b".repeat(64),
  });
  const { result, rerender } = renderHook((symbol: string) => useAgentDockConversation("paper", symbol),
    { initialProps: "AMD" });
  act(() => result.current.setMessage("Earlier question"));
  act(() => result.current.send(provider, { symbol: "AMD" }, true));
  await waitFor(() => expect(result.current.thread[0]?.reply?.status).toBe("answered"));
  act(() => result.current.setMessage("Unsent"));
  rerender("NVDA");
  expect(result.current.thread).toEqual([]);
  expect(result.current.message).toBe("Unsent");
  act(() => result.current.send(provider, { symbol: "NVDA" }, true));
  await waitFor(() => expect(result.current.thread[0]?.reply?.status).toBe("answered"));
  expect(turn.mock.calls[1][5]).toEqual([]);
  act(result.current.clear);
  expect(result.current.messages).toEqual([]);
  expect(turn).toHaveBeenCalledTimes(2);
});
