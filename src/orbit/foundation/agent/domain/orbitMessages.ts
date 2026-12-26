import type { AgentWorkspace } from "@/types/agent";
import type { AgentInlineCard, HitlCardState, ThesisBuilderState } from "@/types/agentInlineCards";
import type { ChatPair, DockExchange, OrbitMessage } from "@/types/orbitChat";

export function messageText(message: OrbitMessage) {
  return message.parts.map(part => part.type === "text" ? part.text : "").join("");
}

export function messageCards(message: OrbitMessage): AgentInlineCard[] {
  const cards: AgentInlineCard[] = [];
  for (const part of message.parts) {
    if (part.type === "data-card") cards.push(part.data);
  }
  return cards;
}

export function dockExchanges(messages: OrbitMessage[]): DockExchange[] {
  const thread: DockExchange[] = [];
  for (const message of messages) {
    const content = messageText(message);
    if (message.role === "user") {
      thread.push({ id: message.id, question: content, cards: [] });
    } else if (message.role === "assistant" && thread.length) {
      const current = thread[thread.length - 1];
      current.cards = messageCards(message);
      if (message.metadata?.status) {
        current.reply = { status: message.metadata.status, content, action: message.metadata.action };
        current.streamingText = undefined;
      } else if (content) {
        current.streamingText = content;
      }
    }
  }
  return thread;
}

export function setHitlCardState(
  messages: OrbitMessage[],
  cardId: string,
  state: HitlCardState | ThesisBuilderState,
  errorMessage?: string | null,
): OrbitMessage[] {
  return messages.map((message) => {
    if (message.role !== "assistant") return message;
    let changed = false;
    const parts = message.parts.map((part) => {
      if (part.type !== "data-card" || part.data.id !== cardId) return part;
      if (part.data.kind === "hitl_alert" || part.data.kind === "hitl_draft") {
        changed = true;
        return {
          ...part,
          data: { ...part.data, state: state as HitlCardState, error_message: errorMessage ?? null },
        };
      }
      if (part.data.kind === "thesis_builder") {
        changed = true;
        return {
          ...part,
          data: { ...part.data, state: state as ThesisBuilderState, error_message: errorMessage ?? null },
        };
      }
      return part;
    });
    return changed ? { ...message, parts } : message;
  });
}

export function upsertInlineCard(messages: OrbitMessage[], card: AgentInlineCard): OrbitMessage[] {
  return messages.map((message) => {
    if (message.role !== "assistant") return message;
    let changed = false;
    const parts = message.parts.map((part) => {
      if (part.type !== "data-card" || part.data.id !== card.id) return part;
      changed = true;
      return { ...part, data: card };
    });
    return changed ? { ...message, parts } : message;
  });
}

export function updateCardMessageReply(
  messages: OrbitMessage[],
  cardId: string,
  content: string,
  status?: OrbitMessage["metadata"] extends infer M ? M extends { status?: infer S } ? S : never : never,
): OrbitMessage[] {
  return messages.map((message) => {
    if (message.role !== "assistant") return message;
    const hasCard = message.parts.some((p) => p.type === "data-card" && p.data.id === cardId);
    if (!hasCard) return message;
    const metadata = status ? { ...message.metadata, status } : message.metadata;
    if (!content) return { ...message, metadata };
    const textIndices = message.parts.reduce<number[]>((acc, p, idx) => (p.type === "text" ? [...acc, idx] : acc), []);
    if (textIndices.length === 0) {
      return { ...message, parts: [...message.parts, { type: "text", text: content }], metadata };
    }
    if (textIndices.length === 1) {
      return { ...message, parts: [...message.parts, { type: "text", text: `\n\n${content}` }], metadata };
    }
    const lastIdx = textIndices[textIndices.length - 1];
    const parts = message.parts.map((p, idx) => (idx === lastIdx ? { type: "text" as const, text: `\n\n${content}` } : p));
    return { ...message, parts, metadata };
  });
}

export function chatHistory(messages: OrbitMessage[], workspace?: AgentWorkspace): ChatPair[] {
  const pairs: ChatPair[] = [];
  const utf8 = new TextEncoder();
  let remaining = 2800;
  for (let i = messages.length - 1; i > 0 && pairs.length < 6; i -= 2) {
    const user = messages[i - 1];
    const reply = messages[i];
    if (user.role !== "user" || !user.metadata?.includeHistory || user.metadata.workspace?.symbol !== workspace?.symbol) break;
    if (reply.role !== "assistant" || reply.metadata?.status !== "answered" || !reply.metadata.receipt) break;
    const question = messageText(user);
    const answer = messageText(reply);
    remaining -= utf8.encode(JSON.stringify({ question, answer })).length;
    if (remaining < 0 || !question.trim() || !answer.trim()) break;
    pairs.unshift({ question, answer, receipt: reply.metadata.receipt });
  }
  return pairs;
}
