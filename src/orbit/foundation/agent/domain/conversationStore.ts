import { Chat } from "@ai-sdk/react";
import { orbitChatTransport } from "@/services/orbitChatTransport";
import type { OrbitMessage } from "@/types/orbitChat";

const MAX_TICKERS_PER_SESSION = 16;

let activeScope: string | null = null;
const sessionChats = new Map<string, Chat<OrbitMessage>>();

function normalizeTickerKey(ticker?: string | null): string {
  const clean = ticker?.trim().toUpperCase();
  return clean && clean.length > 0 ? clean : "__general__";
}

export function getOrCreateSessionChat(scope: string, ticker?: string | null): Chat<OrbitMessage> {
  if (activeScope !== scope) {
    for (const chat of sessionChats.values()) {
      void chat.stop();
    }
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
  const created = new Chat<OrbitMessage>({ transport: orbitChatTransport });
  sessionChats.set(key, created);
  while (sessionChats.size > MAX_TICKERS_PER_SESSION) {
    const oldestKey = sessionChats.keys().next().value;
    if (oldestKey === undefined) break;
    const evicted = sessionChats.get(oldestKey);
    sessionChats.delete(oldestKey);
    void evicted?.stop();
  }
  return created;
}

export function resetSessionChat(scope: string, ticker?: string | null): Chat<OrbitMessage> {
  if (activeScope === scope) {
    const key = normalizeTickerKey(ticker);
    const existing = sessionChats.get(key);
    sessionChats.delete(key);
    void existing?.stop();
  }
  return getOrCreateSessionChat(scope, ticker);
}
