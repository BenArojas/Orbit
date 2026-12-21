import type { AgentControl } from "@/types/agentControls";
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { Chat, useChat } from "@ai-sdk/react";
import type { AgentWorkspace, ProviderSelection } from "@/types/agent";
import type { OrbitChatRequest, OrbitMessage } from "@/types/orbitChat";
import { orbitChatTransport } from "@/services/orbitChatTransport";
import { dockExchanges } from "./domain/orbitMessages";

export function useAgentDockConversation(scope: string, ticker?: string | null) {
  const [message, setMessage] = useState("");
  const [revision, restart] = useState(0);
  const chat = useMemo(() => new Chat<OrbitMessage>({ transport: orbitChatTransport }), [scope, ticker, revision]);
  const { messages, status } = useChat({ chat });
  const pending = useRef<typeof chat | null>(null);
  const thread = useMemo(() => dockExchanges(messages), [messages]);
  useLayoutEffect(() => { setMessage(""); }, [scope]);
  useLayoutEffect(() => () => { void chat.stop(); }, [chat]);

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

  return { message, setMessage, thread, messages, send, clear: () => restart(n => n + 1), sending: status === "submitted" || status === "streaming" };
}
