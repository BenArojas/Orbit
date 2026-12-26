import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useChat } from "@ai-sdk/react";
import { agentApi } from "@/services/agentApi";
import type { AgentWorkspace, ProviderSelection } from "@/types/agent";
import type { AgentControl } from "@/types/agentControls";
import type { AgentStreamProgress, HitlResolutionInput } from "@/types/agentInlineCards";
import type { OrbitChatRequest, OrbitMessage } from "@/types/orbitChat";
import {
  getOrCreateSessionChat,
  resetSessionChat,
  setSessionProgress,
  subscribeSessionProgress,
} from "./domain/conversationStore";
import {
  dockExchanges,
  setHitlCardState,
  updateCardMessageReply,
  upsertInlineCard,
} from "./domain/orbitMessages";

interface ApplyResumeOptions {
  chat: ReturnType<typeof getOrCreateSessionChat>;
  input: HitlResolutionInput;
  setMessages: (fn: (prev: OrbitMessage[]) => OrbitMessage[]) => void;
  onConfirmed?: (kind: "hitl_alert" | "hitl_draft") => void;
}

async function runHitlResumeStream({ chat, input, setMessages, onConfirmed }: ApplyResumeOptions) {
  let streamedText = "";
  let settledCard = false;
  const stream = agentApi.resumeTurnStream({
    thread_id: input.thread_id,
    interrupt_id: input.interrupt_id,
    decision: input.decision,
    ...(input.graph_kind ? { graph_kind: input.graph_kind } : {}),
    alert_edits: input.alert_edits,
    draft_edits: input.draft_edits,
    ...(input.thesis_edits ? { thesis_edits: input.thesis_edits } : {}),
  });
  for await (const chunk of stream) {
    if (chunk.type === "progress" && chunk.progress) {
      setSessionProgress(chat, chunk.progress.state === "running" ? chunk.progress : null);
    } else if (chunk.type === "card" && chunk.card) {
      settledCard = true;
      setMessages((prev) => upsertInlineCard(prev, chunk.card!));
      if (chunk.card.kind === "hitl_alert" && chunk.card.state === "confirmed") onConfirmed?.("hitl_alert");
      if ((chunk.card.kind === "hitl_draft" || chunk.card.kind === "thesis_builder") && chunk.card.state === "confirmed") {
        onConfirmed?.("hitl_draft");
      }
    } else if (chunk.type === "delta" && chunk.delta) {
      streamedText += chunk.delta;
      const snapshot = streamedText;
      setMessages((prev) => updateCardMessageReply(prev, input.cardId, snapshot));
    } else if (chunk.type === "done" && chunk.reply) {
      const finalText = streamedText || chunk.reply.content;
      setMessages((prev) => updateCardMessageReply(prev, input.cardId, finalText, chunk.reply!.status));
    }
  }
  return settledCard;
}

export function useAgentDockConversation(
  scope: string,
  ticker?: string | null,
  onHitlConfirmed?: (kind: "hitl_alert" | "hitl_draft") => void,
) {
  const [message, setMessage] = useState("");
  const [revision, setRevision] = useState(0);
  const [progress, setProgress] = useState<AgentStreamProgress | null>(null);
  const [resuming, setResuming] = useState(false);
  const chat = useMemo(() => getOrCreateSessionChat(scope, ticker), [scope, ticker, revision]);
  const { messages, setMessages, status } = useChat({ chat });
  const pending = useRef<typeof chat | null>(null);
  const resumingCards = useRef(new Set<string>());
  const thread = useMemo(() => dockExchanges(messages), [messages]);
  const sending = status === "submitted" || status === "streaming" || resuming;
  useLayoutEffect(() => { setMessage(""); }, [scope]);
  useEffect(() => subscribeSessionProgress(chat, setProgress), [chat]);

  function send(connection: ProviderSelection, workspace?: AgentWorkspace, includeHistory = false, controls?: AgentControl[]) {
    const question = message.trim();
    if (!question || pending.current === chat) return;
    pending.current = chat;
    setMessage("");
    void chat.sendMessage({ text: question, metadata: { workspace, includeHistory } }, {
      body: { connection, controls } satisfies OrbitChatRequest,
    }).finally(() => {
      if (pending.current === chat) pending.current = null;
    });
  }

  async function resolveHitl(input: HitlResolutionInput) {
    if (resumingCards.current.has(input.cardId)) return;
    resumingCards.current.add(input.cardId);
    setResuming(true);
    const restoreState = input.fallback_state ?? "pending_confirm";
    setMessages((prev) => setHitlCardState(prev, input.cardId, "submitting"));
    try {
      const settled = await runHitlResumeStream({ chat, input, setMessages, onConfirmed: onHitlConfirmed });
      if (!settled) {
        setMessages((prev) => setHitlCardState(prev, input.cardId, restoreState, "Could not finish confirmation. Try again."));
      }
    } catch {
      setMessages((prev) => setHitlCardState(prev, input.cardId, restoreState, "Could not reach Orbit backend. Nothing was saved."));
    } finally {
      setSessionProgress(chat, null);
      resumingCards.current.delete(input.cardId);
      setResuming(false);
    }
  }

  function clear() {
    resetSessionChat(scope, ticker);
    setRevision(n => n + 1);
  }

  return {
    message,
    setMessage,
    thread,
    messages,
    progress: sending ? progress : null,
    send,
    resolveHitl,
    clear,
    sending,
  };
}
