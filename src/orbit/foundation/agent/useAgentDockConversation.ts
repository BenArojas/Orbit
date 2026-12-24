import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { useChat } from "@ai-sdk/react";
import type { AgentWorkspace, ProviderSelection } from "@/types/agent";
import type { AgentControl } from "@/types/agentControls";
import type { OrbitChatRequest } from "@/types/orbitChat";
import { getOrCreateSessionChat, resetSessionChat } from "./domain/conversationStore";
import { dockExchanges } from "./domain/orbitMessages";

export function useAgentDockConversation(scope: string, ticker?: string | null) {
  const [message, setMessage] = useState("");
  const [revision, setRevision] = useState(0);
  const chat = useMemo(() => getOrCreateSessionChat(scope, ticker), [scope, ticker, revision]);
  const { messages, status } = useChat({ chat });
  const pending = useRef<typeof chat | null>(null);
  const thread = useMemo(() => dockExchanges(messages), [messages]);
  useLayoutEffect(() => { setMessage(""); }, [scope]);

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

  function clear() {
    resetSessionChat(scope, ticker);
    setRevision(n => n + 1);
  }

  return {
    message,
    setMessage,
    thread,
    messages,
    send,
    clear,
    sending: status === "submitted" || status === "streaming",
  };
}
