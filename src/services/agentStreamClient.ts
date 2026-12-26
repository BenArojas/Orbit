import { sidecarPostStream } from "@/lib/sidecarClient";
import type { AgentReply, AgentStreamChunk, AgentWorkspace, ProviderSelection } from "@/types/agent";
import type { AgentControl } from "@/types/agentControls";
import type { HitlAlertEdits, HitlDraftEdits, ThesisResumeEdits } from "@/types/agentInlineCards";
import type { ReviewSelection, ReviewSnapshot } from "@/types/agentReview";
import type { ChatPair, OrbitMessageChunk } from "@/types/orbitChat";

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

interface StreamState {
  streamStarted: boolean;
  textStarted: boolean;
  deltaCount: number;
  finalReply: AgentReply | undefined;
}

export interface HitlResumeStreamPayload {
  thread_id: string;
  interrupt_id: string;
  decision: "confirm" | "cancel";
  graph_kind?: "hitl" | "thesis";
  alert_edits?: HitlAlertEdits;
  draft_edits?: HitlDraftEdits;
  thesis_edits?: ThesisResumeEdits;
}

export function streamAgentTurn(
  payload: AgentTurnStreamPayload,
  signal?: AbortSignal,
): AsyncGenerator<AgentStreamChunk> {
  return sidecarPostStream<AgentStreamChunk>("/agent/turn/stream", payload, signal);
}

export function streamResumeTurn(
  payload: HitlResumeStreamPayload,
  signal?: AbortSignal,
): AsyncGenerator<AgentStreamChunk> {
  return sidecarPostStream<AgentStreamChunk>("/agent/turn/resume", payload, signal);
}

function ensureStreamStart(
  controller: ReadableStreamDefaultController<OrbitMessageChunk>,
  state: StreamState,
) {
  if (!state.streamStarted) {
    controller.enqueue({ type: "start" });
    state.streamStarted = true;
  }
}

function enqueueStreamChunk(
  chunk: AgentStreamChunk,
  controller: ReadableStreamDefaultController<OrbitMessageChunk>,
  state: StreamState,
) {
  if (chunk.type === "progress" && chunk.progress) {
    ensureStreamStart(controller, state);
    controller.enqueue({
      type: "data-progress",
      id: chunk.id ?? chunk.progress.id,
      data: chunk.progress,
      transient: true,
    });
  } else if (chunk.type === "card" && chunk.card) {
    ensureStreamStart(controller, state);
    controller.enqueue({
      type: "data-card",
      id: chunk.id ?? chunk.card.id,
      data: chunk.card,
    });
  } else if (chunk.type === "delta" && chunk.delta) {
    ensureStreamStart(controller, state);
    if (!state.textStarted) {
      controller.enqueue({ type: "text-start", id: "answer" });
      state.textStarted = true;
    }
    state.deltaCount += 1;
    controller.enqueue({ type: "text-delta", id: "answer", delta: chunk.delta });
  } else if (chunk.type === "done" && chunk.reply) {
    state.finalReply = chunk.reply;
  }
}

async function consumeChunks(
  generator: AsyncGenerator<AgentStreamChunk>,
  controller: ReadableStreamDefaultController<OrbitMessageChunk>,
  signal?: AbortSignal,
): Promise<StreamState> {
  const state: StreamState = {
    streamStarted: false,
    textStarted: false,
    deltaCount: 0,
    finalReply: undefined,
  };
  for await (const chunk of generator) {
    signal?.throwIfAborted();
    enqueueStreamChunk(chunk, controller, state);
  }
  return state;
}

export function agentStreamToUiChunks(
  generator: AsyncGenerator<AgentStreamChunk>,
  options: {
    unavailableContent: string;
    fallback?: () => Promise<AgentReply>;
    onChangedReview?: (snapshot: ReviewSnapshot) => void;
    signal?: AbortSignal;
  },
): ReadableStream<OrbitMessageChunk> {
  const { unavailableContent, fallback, onChangedReview, signal } = options;
  return new ReadableStream<OrbitMessageChunk>({
    async start(controller) {
      let state: StreamState = {
        streamStarted: false,
        textStarted: false,
        deltaCount: 0,
        finalReply: undefined,
      };
      try {
        state = await consumeChunks(generator, controller, signal);
      } catch (err) {
        if (signal?.aborted) { controller.error(err); return; }
        state.finalReply = await resolveFallbackReply(fallback, unavailableContent, signal);
      }
      finishUiStream(controller, state, unavailableContent, onChangedReview);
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
  controller: ReadableStreamDefaultController<OrbitMessageChunk>,
  state: StreamState,
  unavailableContent: string,
  onChangedReview?: (snapshot: ReviewSnapshot) => void,
) {
  let effective: AgentReply = state.finalReply ?? { status: "unavailable", content: unavailableContent };
  if (effective.review?.status === "changed" && onChangedReview) {
    onChangedReview(effective.review);
    effective = { status: "unavailable", content: unavailableContent };
  }
  const meta = { status: effective.status, receipt: effective.history_receipt, action: effective.action ?? null };
  if (!state.streamStarted) {
    controller.enqueue({ type: "start", messageMetadata: meta });
    state.streamStarted = true;
  }
  if (state.deltaCount === 0 && effective.content) {
    if (!state.textStarted) {
      controller.enqueue({ type: "text-start", id: "answer" });
      state.textStarted = true;
    }
    controller.enqueue({ type: "text-delta", id: "answer", delta: effective.content });
  }
  if (state.textStarted) {
    controller.enqueue({ type: "text-end", id: "answer" });
  }
  controller.enqueue({ type: "finish", finishReason: "stop", messageMetadata: meta });
  controller.close();
}
