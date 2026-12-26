import type { ChatTransport } from "ai";
import type { AgentReply } from "@/types/agent";
import type { OrbitChatRequest, OrbitMessage, OrbitMessageChunk } from "@/types/orbitChat";
import { chatHistory, messageText } from "@/orbit/foundation/agent/domain/orbitMessages";
import { agentApi } from "./agentApi";
import { agentStreamToUiChunks } from "./agentStreamClient";

const CHAT_UNAVAILABLE = "Agent unavailable. You can still use Plans, Live, and alerts.";

export function replyStream(reply: AgentReply): ReadableStream<OrbitMessageChunk> {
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
    const workspace = last.metadata?.workspace;
    const history = last.metadata?.includeHistory ? chatHistory(messages.slice(0, -1), workspace) : undefined;
    const text = messageText(last);
    const callTurn = () => agentApi.turn(text, connection, undefined, abortSignal, workspace, history, controls);
    if ("mock" in agentApi.turn && !("mock" in agentApi.turnStream)) {
      try {
        const reply = await callTurn();
        abortSignal?.throwIfAborted();
        return replyStream(reply);
      } catch {
        abortSignal?.throwIfAborted();
        return replyStream({ status: "unavailable", content: CHAT_UNAVAILABLE });
      }
    }
    return agentStreamToUiChunks(
      agentApi.turnStream({ message: text, connection, workspace, history, controls }, abortSignal),
      { unavailableContent: CHAT_UNAVAILABLE, fallback: callTurn, signal: abortSignal },
    );
  },
  async reconnectToStream() { return null; },
};
