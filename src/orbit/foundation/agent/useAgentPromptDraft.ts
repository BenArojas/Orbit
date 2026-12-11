import { useEffect, useRef, type Dispatch, type RefObject, type SetStateAction } from "react";

export type AgentPromptRequest = { id: number; prompt: string; replace?: boolean };

export function useAgentPromptDraft(
  open: boolean, request: AgentPromptRequest | null | undefined,
  setMessage: Dispatch<SetStateAction<string>>, input: RefObject<HTMLTextAreaElement | null>,
) {
  const handled = useRef<number | null>(null);
  useEffect(() => {
    if (!open || !request || request.id === handled.current) return;
    handled.current = request.id;
    setMessage((message) => {
      if (request.replace) return request.prompt.slice(0, 4000);
      const combined = message.trim() ? `${message.trimEnd()}\n\n${request.prompt}` : request.prompt;
      return combined.length <= 4000 ? combined : message;
    });
    input.current?.focus();
  }, [open, request, setMessage, input]);
}
