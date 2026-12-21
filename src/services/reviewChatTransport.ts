import type { ChatTransport } from "ai";
import type { OrbitMessage } from "@/types/orbitChat";
import type { ReviewRequestBody } from "@/types/reviewDialogue";
import { chatHistory, messageText } from "@/orbit/foundation/agent/domain/orbitMessages";
import { agentApi } from "./agentApi";
import { replyStream } from "./orbitChatTransport";

export const reviewChatTransport: ChatTransport<OrbitMessage> = {
  async sendMessages({ trigger, body, messages, abortSignal }) {
    const last = messages[messages.length - 1];
    const input = body as Partial<ReviewRequestBody> | undefined;
    if (trigger !== "submit-message" || last?.role !== "user" || !input?.reviewId ||
        !input.selection || !input.connection || !input.signal || !input.changed) {
      throw new Error("Missing verified review.");
    }
    const { signal, connection, selection, reviewId, changed } = input;
    const history = last.metadata?.includeHistory ? chatHistory(messages.slice(0, -1)) : undefined;
    const unavailable = () => replyStream({ status: "unavailable", content: "Provider explanation unavailable." });
    signal.throwIfAborted();
    abortSignal?.throwIfAborted();
    try {
      const reply = await agentApi.explainReview(messageText(last), connection, selection, reviewId, signal, history, input.controls);
      signal.throwIfAborted();
      abortSignal?.throwIfAborted();
      if (reply.review?.status === "changed") {
        changed(reply.review);
        return unavailable();
      }
      return replyStream({ ...reply, action: reply.action ?? null });
    } catch {
      signal.throwIfAborted();
      abortSignal?.throwIfAborted();
      return unavailable();
    }
  },
  async reconnectToStream() { return null; },
};
