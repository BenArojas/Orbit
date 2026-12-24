import type { UIMessageChunk } from "ai";
import { sidecarPostStream } from "@/lib/sidecarClient";
import type { AgentReply, AgentStreamChunk, AgentWorkspace, ProviderSelection } from "@/types/agent";
import type { AgentControl } from "@/types/agentControls";
import type { ReviewSelection, ReviewSnapshot } from "@/types/agentReview";
import type { ChatPair } from "@/types/orbitChat";

export interface AgentTurnStreamPayload {
  message: string;
  connection: ProviderSelection;
  checkin_id?: string;
  workspace?: AgentWorkspace;
  history?: ChatPair[];
  review_history?: ChatPair[];
  controls?: AgentControl[];
  selection?: ReviewSelection;
  review_id?: string;
}

export function streamAgentTurn(
  payload: AgentTurnStreamPayload,
  signal?: AbortSignal,
): AsyncGenerator<AgentStreamChunk> {
  return sidecarPostStream<AgentStreamChunk>("/agent/turn/stream", payload, signal);
}

async function consumeChunks(
  generator: AsyncGenerator<AgentStreamChunk>,
  controller: ReadableStreamDefaultController<UIMessageChunk>,
  signal?: AbortSignal,
) {
  let started = false;
  let deltaCount = 0;
  let finalReply: AgentReply | undefined;
  for await (const chunk of generator) {
    signal?.throwIfAborted();
    if (chunk.type === "delta" && chunk.delta) {
      if (!started) {
        controller.enqueue({ type: "start" });
        controller.enqueue({ type: "text-start", id: "answer" });
        started = true;
      }
      deltaCount += 1;
      controller.enqueue({ type: "text-delta", id: "answer", delta: chunk.delta });
    } else if (chunk.type === "done" && chunk.reply) {
      finalReply = chunk.reply;
    }
  }
  return { started, deltaCount, finalReply };
}

export function agentStreamToUiChunks(
  generator: AsyncGenerator<AgentStreamChunk>,
  options: {
    unavailableContent: string;
    fallback?: () => Promise<AgentReply>;
    onChangedReview?: (snapshot: ReviewSnapshot) => void;
    signal?: AbortSignal;
  },
): ReadableStream<UIMessageChunk> {
  const { unavailableContent, fallback, onChangedReview, signal } = options;
  return new ReadableStream<UIMessageChunk>({
    async start(controller) {
      let state = { started: false, deltaCount: 0, finalReply: undefined as AgentReply | undefined };
      try {
        state = await consumeChunks(generator, controller, signal);
      } catch (err) {
        if (signal?.aborted) { controller.error(err); return; }
        state.finalReply = await resolveFallbackReply(fallback, unavailableContent, signal);
      }
      finishUiStream(controller, state.finalReply, state.started, state.deltaCount, unavailableContent, onChangedReview);
    },
  });
}

async function resolveFallbackReply(
  fallback: (() => Promise<AgentReply>) | undefined,
  unavailableContent: string,
  signal?: AbortSignal,
): Promise<AgentReply> {
  if (!fallback) return { status: "unavailable", content: unavailableContent };
  try {
    const reply = await fallback();
    signal?.throwIfAborted();
    return reply;
  } catch {
    return { status: "unavailable", content: unavailableContent };
  }
}

function finishUiStream(
  controller: ReadableStreamDefaultController<UIMessageChunk>,
  reply: AgentReply | undefined,
  started: boolean,
  deltaCount: number,
  unavailableContent: string,
  onChangedReview?: (snapshot: ReviewSnapshot) => void,
) {
  let effective: AgentReply = reply ?? { status: "unavailable", content: unavailableContent };
  if (effective.review?.status === "changed" && onChangedReview) {
    onChangedReview(effective.review);
    effective = { status: "unavailable", content: unavailableContent };
  }
  const meta = { status: effective.status, receipt: effective.history_receipt, action: effective.action ?? null };
  if (!started) {
    controller.enqueue({ type: "start", messageMetadata: meta });
    controller.enqueue({ type: "text-start", id: "answer" });
  }
  if (deltaCount === 0 && effective.content) {
    controller.enqueue({ type: "text-delta", id: "answer", delta: effective.content });
  }
  controller.enqueue({ type: "text-end", id: "answer" });
  controller.enqueue({ type: "finish", finishReason: "stop", messageMetadata: meta });
  controller.close();
}
