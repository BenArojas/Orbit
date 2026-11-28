import { useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { agentApi } from "@/services/agentApi";
import type { AgentReply, ProviderSelection } from "@/types/agent";

interface DockExchange {
  id: number;
  question: string;
  reply?: AgentReply;
}

export function useAgentDockConversation() {
  const [message, setMessage] = useState("");
  const [thread, setThread] = useState<DockExchange[]>([]);
  const serial = useRef(0);
  const submitting = useRef(false);
  const finish = (id: number, reply: AgentReply) => {
    setThread((items) => items.map((item) => item.id === id ? { ...item, reply } : item));
  };
  const turn = useMutation({
    mutationFn: ({ question, connection }: { id: number; question: string; connection: ProviderSelection }) =>
      agentApi.turn(question, connection),
    onSettled: () => { submitting.current = false; },
    onSuccess: (reply, { id }) => finish(id, reply),
    onError: (_, { id }) => finish(id, {
      status: "unavailable", content: "Agent unavailable. You can still use Plans, Live, and alerts.",
    }),
  });

  function send(connection: ProviderSelection) {
    const question = message.trim();
    if (!question || submitting.current) return;
    submitting.current = true;
    const id = ++serial.current;
    setThread((items) => [...items, { id, question }]);
    setMessage("");
    turn.mutate({ id, question, connection });
  }

  return { message, setMessage, thread, send, sending: turn.isPending };
}
