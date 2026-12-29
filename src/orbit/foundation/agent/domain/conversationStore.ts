import { Chat } from "@ai-sdk/react";
import { orbitChatTransport } from "@/services/orbitChatTransport";
import type { AgentStreamProgress } from "@/types/agentInlineCards";
import type { OrbitMessage } from "@/types/orbitChat";

const MAX_TICKERS_PER_SESSION = 16;

type ProgressListener = (progress: AgentStreamProgress | null) => void;

interface ProgressChannel {
  current: AgentStreamProgress | null;
  active: Map<string, AgentStreamProgress>;
  listeners: Set<ProgressListener>;
}

let activeScope: string | null = null;
const sessionChats = new Map<string, Chat<OrbitMessage>>();
const progressChannels = new WeakMap<Chat<OrbitMessage>, ProgressChannel>();

function normalizeTickerKey(ticker?: string | null): string {
  const clean = ticker?.trim().toUpperCase();
  return clean && clean.length > 0 ? clean : "__general__";
}

function publishProgress(channel: ProgressChannel, next: AgentStreamProgress | null) {
  channel.current = next;
  for (const listener of channel.listeners) {
    listener(next);
  }
}

function applyProgressEvent(channel: ProgressChannel, event: AgentStreamProgress) {
  if (event.state === "running") {
    channel.active.set(event.id, event);
    publishProgress(channel, event);
    return;
  }
  channel.active.delete(event.id);
  const remaining = Array.from(channel.active.values());
  publishProgress(channel, remaining.length > 0 ? remaining[remaining.length - 1] : null);
}

function clearProgress(channel: ProgressChannel) {
  channel.active.clear();
  publishProgress(channel, null);
}

function createSessionChat(): Chat<OrbitMessage> {
  const channel: ProgressChannel = { current: null, active: new Map(), listeners: new Set() };
  const created = new Chat<OrbitMessage>({
    transport: orbitChatTransport,
    onData(part) {
      if (part.type !== "data-progress") return;
      applyProgressEvent(channel, part.data);
    },
    onFinish() {
      clearProgress(channel);
    },
    onError() {
      clearProgress(channel);
    },
  });
  progressChannels.set(created, channel);
  return created;
}

function stopSessionChat(chat: Chat<OrbitMessage> | undefined) {
  if (!chat) return;
  const channel = progressChannels.get(chat);
  if (channel) clearProgress(channel);
  void chat.stop();
}

export function setSessionProgress(
  chat: Chat<OrbitMessage>,
  progress: AgentStreamProgress | null,
): void {
  const channel = progressChannels.get(chat);
  if (!channel) return;
  if (progress === null) {
    clearProgress(channel);
  } else {
    applyProgressEvent(channel, progress);
  }
}

export function subscribeSessionProgress(
  chat: Chat<OrbitMessage>,
  listener: ProgressListener,
): () => void {
  const channel = progressChannels.get(chat);
  if (!channel) {
    listener(null);
    return () => {};
  }
  channel.listeners.add(listener);
  listener(channel.current);
  return () => { channel.listeners.delete(listener); };
}

export function getOrCreateSessionChat(scope: string, ticker?: string | null): Chat<OrbitMessage> {
  if (activeScope !== scope) {
    for (const chat of sessionChats.values()) stopSessionChat(chat);
    sessionChats.clear();
    activeScope = scope;
  }
  const key = normalizeTickerKey(ticker);
  const existing = sessionChats.get(key);
  if (existing) {
    sessionChats.delete(key);
    sessionChats.set(key, existing);
    return existing;
  }
  const created = createSessionChat();
  sessionChats.set(key, created);
  while (sessionChats.size > MAX_TICKERS_PER_SESSION) {
    const oldestKey = sessionChats.keys().next().value;
    if (oldestKey === undefined) break;
    const evicted = sessionChats.get(oldestKey);
    sessionChats.delete(oldestKey);
    stopSessionChat(evicted);
  }
  return created;
}

export function resetSessionChat(scope: string, ticker?: string | null): Chat<OrbitMessage> {
  if (activeScope === scope) {
    const key = normalizeTickerKey(ticker);
    const existing = sessionChats.get(key);
    sessionChats.delete(key);
    stopSessionChat(existing);
  }
  return getOrCreateSessionChat(scope, ticker);
}
