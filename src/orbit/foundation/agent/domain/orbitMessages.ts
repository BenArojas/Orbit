import type { AgentWorkspace } from "@/types/agent";
import type { ChatPair, DockExchange, OrbitMessage } from "@/types/orbitChat";

export function messageText(message: OrbitMessage) {
  return message.parts.map(part => part.type === "text" ? part.text : "").join("");
}

export function dockExchanges(messages: OrbitMessage[]): DockExchange[] {
  const thread: DockExchange[] = [];
  for (const message of messages) {
    const content = messageText(message);
    if (message.role === "user") {
      thread.push({ id: message.id, question: content });
    } else if (message.role === "assistant" && message.metadata?.status && thread.length) {
      thread[thread.length - 1].reply = { status: message.metadata.status, content, action: message.metadata.action };
    }
  }
  return thread;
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
