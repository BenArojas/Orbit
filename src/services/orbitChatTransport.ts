import type { ChatTransport, UIMessageChunk } from "ai";
import type { AgentReply } from "@/types/agent";
import type { OrbitChatRequest, OrbitMessage } from "@/types/orbitChat";
import { chatHistory, messageText } from "@/orbit/foundation/agent/domain/orbitMessages";
import { agentApi } from "./agentApi";

export function replyStream(reply: AgentReply): ReadableStream<UIMessageChunk> {
  return new ReadableStream({
    start(controller) {
      controller.enqueue({ type: "start", messageMetadata: { status: reply.status, receipt: reply.history_receipt, action: reply.action } });
      controller.enqueue({ type: "text-start", id: "answer" });
      controller.enqueue({ type: "text-delta", id: "answer", delta: reply.content });
      controller.enqueue({ type: "text-end", id: "answer" });
      controller.enqueue({ type: "finish", finishReason: "stop" });
      controller.close();
    },
  });
}

export const orbitChatTransport: ChatTransport<OrbitMessage> = {
  async sendMessages({ messages, trigger, abortSignal, body }) {
    const last = messages[messages.length - 1];
    const { connection, controls } = (body as Partial<OrbitChatRequest> | undefined) ?? {};
    if (trigger !== "submit-message" || last?.role !== "user" || !connection) {
      throw new Error("Expected an explicit Orbit message.");
    }
    abortSignal?.throwIfAborted();
    try {
      const workspace = last.metadata?.workspace;
      const history = last.metadata?.includeHistory ? chatHistory(messages.slice(0, -1), workspace) : undefined;
      const reply = await agentApi.turn(messageText(last), connection, undefined, abortSignal, workspace, history, controls);
      abortSignal?.throwIfAborted();
      return replyStream(reply);
    } catch {
      abortSignal?.throwIfAborted();
      return replyStream({ status: "unavailable", content: "Agent unavailable. You can still use Plans, Live, and alerts." });
    }
  },
  async reconnectToStream() { return null; },
};
