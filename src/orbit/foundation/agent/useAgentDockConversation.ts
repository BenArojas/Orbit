import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useChat } from "@ai-sdk/react";
import { agentApi } from "@/services/agentApi";
import type { AgentWorkspace, ProviderSelection } from "@/types/agent";
import type { AgentControl } from "@/types/agentControls";
import type { AgentInlineCard, AgentStreamProgress, HitlResolutionInput } from "@/types/agentInlineCards";
import type { DockExchange, OrbitChatRequest, OrbitMessage } from "@/types/orbitChat";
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

function isRetryCardWithError(card: AgentInlineCard | undefined): boolean {
  if (!card) return false;
  if (card.kind === "hitl_alert" || card.kind === "hitl_draft") {
    return card.state === "pending_confirm" && Boolean(card.error_message);
  }
  if (card.kind === "thesis_builder") {
    return (card.state === "needs_input" || card.state === "select_alternatives") && Boolean(card.error_message);
  }
  return false;
}

function buildContentVersion(thread: readonly DockExchange[], progress: AgentStreamProgress | null): string {
  const last = thread[thread.length - 1];
  const cardSig = thread.map((ex) => (ex.cards ?? []).map((c) => `${c.id}:${"state" in c ? c.state : c.status}`).join(",")).join("|");
  const textLen = (last?.reply?.content.length ?? 0) + (last?.streamingText?.length ?? 0);
  return `${thread.length}:${cardSig}:${textLen}:${progress?.id ?? ""}`;
}

async function runHitlResumeStream({ chat, input, setMessages, onConfirmed }: ApplyResumeOptions) {
  let streamedText = "";
  let settledCard = false;
  let lastCard: AgentInlineCard | undefined;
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
      lastCard = chunk.card;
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
      const skipErrorEcho = !streamedText && isRetryCardWithError(lastCard);
      const finalText = skipErrorEcho ? "" : (streamedText || chunk.reply.content);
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
  const [resumingByChat, setResumingByChat] = useState<Map<object, string[]>>(() => new Map());
  const chat = useMemo(() => getOrCreateSessionChat(scope, ticker), [scope, ticker, revision]);
  const { messages, setMessages, status } = useChat({ chat });
  const pending = useRef<typeof chat | null>(null);
  const activeResumes = useRef(new Set<string>());
  const thread = useMemo(() => dockExchanges(messages), [messages]);
  const activeChatCardIds = resumingByChat.get(chat) ?? [];
  const sending = status === "submitted" || status === "streaming" || activeChatCardIds.length > 0;
  const activeProgress = sending ? progress : null;
  const progressTargetCardId = activeChatCardIds[activeChatCardIds.length - 1] ?? null;
  const contentVersion = useMemo(() => buildContentVersion(thread, activeProgress), [thread, activeProgress]);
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
    if (activeResumes.current.has(input.cardId)) return;
    const targetChat = chat;
    activeResumes.current.add(input.cardId);
    setResumingByChat((prev) => {
      const next = new Map(prev);
      const cur = next.get(targetChat) ?? [];
      next.set(targetChat, [...cur, input.cardId]);
      return next;
    });
    const restoreState = input.fallback_state ?? "pending_confirm";
    setMessages((prev) => setHitlCardState(prev, input.cardId, "submitting"));
    try {
      const settled = await runHitlResumeStream({ chat: targetChat, input, setMessages, onConfirmed: onHitlConfirmed });
      if (!settled) {
        setMessages((prev) => setHitlCardState(prev, input.cardId, restoreState, "Could not finish confirmation. Try again."));
      }
    } catch {
      setMessages((prev) => setHitlCardState(prev, input.cardId, restoreState, "Could not reach Orbit backend. Nothing was saved."));
    } finally {
      setSessionProgress(targetChat, null);
      activeResumes.current.delete(input.cardId);
      setResumingByChat((prev) => {
        const next = new Map(prev);
        const remaining = (next.get(targetChat) ?? []).filter((id) => id !== input.cardId);
        if (remaining.length > 0) next.set(targetChat, remaining);
        else next.delete(targetChat);
        return next;
      });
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
    progress: activeProgress,
    progressTargetCardId,
    contentVersion,
    send,
    resolveHitl,
    clear,
    sending,
  };
}
