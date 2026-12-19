import { useLayoutEffect, useMemo, useState } from "react";
import { Chat, useChat } from "@ai-sdk/react";
import { reviewChatTransport } from "@/services/reviewChatTransport";
import type { OrbitMessage } from "@/types/orbitChat";
import type { ReviewRequestBody } from "@/types/reviewDialogue";
import { dockExchanges } from "./domain/orbitMessages";

export function useReviewDialogue(scope?: string, reviewId?: string | null) {
  const [revision, restart] = useState(0);
  const chat = useMemo(() => new Chat<OrbitMessage>({ transport: reviewChatTransport }), [scope, reviewId, revision]);
  const { messages } = useChat({ chat });
  useLayoutEffect(() => () => { void chat.stop(); }, [chat]);
  const exchanges = useMemo(() => dockExchanges(messages), [messages]);
  function ask(question: string, body: ReviewRequestBody, includeHistory: boolean) {
    return chat.sendMessage({ text: question, metadata: { includeHistory } }, { body });
  }
  return { messages, exchanges, ask, clear: () => restart(n => n + 1) };
}
