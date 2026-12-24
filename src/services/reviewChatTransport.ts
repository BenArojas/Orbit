import type { ChatTransport } from "ai";
import type { OrbitMessage } from "@/types/orbitChat";
import type { ReviewRequestBody } from "@/types/reviewDialogue";
import { chatHistory, messageText } from "@/orbit/foundation/agent/domain/orbitMessages";
import { agentApi } from "./agentApi";
import { agentStreamToUiChunks } from "./agentStreamClient";
import { replyStream } from "./orbitChatTransport";

const REVIEW_UNAVAILABLE = "Explanation unavailable right now. Your local findings remain above.";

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
    const unavailable = () => replyStream({ status: "unavailable", content: REVIEW_UNAVAILABLE });
    signal.throwIfAborted();
    abortSignal?.throwIfAborted();
    const text = messageText(last);
    const callExplain = () => agentApi.explainReview(text, connection, selection, reviewId, signal, history, input.controls);
    if ("mock" in agentApi.explainReview && !("mock" in agentApi.turnStream)) {
      try {
        const reply = await callExplain();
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
    }
    return agentStreamToUiChunks(
      agentApi.turnStream(
        { message: text, connection, selection, review_id: reviewId, review_history: history, controls: input.controls },
        signal,
      ),
      { unavailableContent: REVIEW_UNAVAILABLE, fallback: callExplain, onChangedReview: changed, signal },
    );
  },
  async reconnectToStream() { return null; },
};
