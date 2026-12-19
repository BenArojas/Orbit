import { Chat } from "@ai-sdk/react";
import { afterEach, expect, it, vi } from "vitest";
import type { OrbitMessage } from "@/types/orbitChat";
import { agentApi } from "./agentApi";
import { orbitChatTransport } from "./orbitChatTransport";

afterEach(() => { vi.restoreAllMocks(); });

it("uses a single SDK request per turn and forwards only eligible exchanges", async () => {
  const receipt = "f".repeat(64);
  const api = vi.spyOn(agentApi, "turn").mockResolvedValue({ status: "answered", content: "Reply", history_receipt: receipt });
  const chat = new Chat<OrbitMessage>({ transport: orbitChatTransport });
  const body = { connection: { provider: "openai", model: null, custom_images: false, custom_tools: false } };
  const metadata = { workspace: { symbol: "AMD" }, includeHistory: true };
  await chat.sendMessage({ text: "What happened?", metadata }, { body });
  await chat.sendMessage({ text: "Why?", metadata }, { body });
  await chat.sendMessage({ text: "Stop sharing", metadata: { ...metadata, includeHistory: false } }, { body });
  await chat.sendMessage({ text: "Restart", metadata }, { body });
  expect(api.mock.calls.map(args => args[5])).toEqual([
    [], [{ question: "What happened?", answer: "Reply", receipt }], undefined, [],
  ]);
});
