import { useLayoutEffect, type KeyboardEvent, type RefObject } from "react";
import { Button } from "@ui-sdk/react/button";
import { Textarea } from "@ui-sdk/react/textarea";
import type { useAgentContext } from "../useAgentContext";
import { AgentContextLine } from "./AgentContextLine";

export interface AgentComposerPodProps {
  context: ReturnType<typeof useAgentContext>;
  onClearChat?: () => void;
  placeholder: string;
  connected: boolean;
  sending: boolean;
  message: string;
  setMessage: (value: string) => void;
  input: RefObject<HTMLTextAreaElement | null>;
  onSubmit: () => void;
}

export function AgentComposerPod({
  context, onClearChat, placeholder, connected, sending, message, setMessage, input, onSubmit,
}: AgentComposerPodProps) {
  useLayoutEffect(() => {
    const el = input.current;
    if (!el) return;
    // Empty: let CSS set the one-line height (measuring while the dock is hidden gives a bogus scrollHeight).
    if (!message) { el.style.height = ""; return; }
    el.style.height = "auto";
    el.style.height = `${Math.min(160, Math.max(32, el.scrollHeight))}px`;
  }, [input, message]);

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing || !event.isTrusted) return;
    event.preventDefault();
    if (connected && !sending && message.trim()) event.currentTarget.form?.requestSubmit();
  }

  return (
    <div className="agent-composer-pod" data-agent-hidden="">
      <AgentContextLine context={context} onClear={onClearChat} />
      <form className="dock-composer" data-agent-hidden="" onSubmit={(event) => {
        event.preventDefault();
        if (event.nativeEvent.isTrusted && connected) onSubmit();
      }}>
        <label htmlFor="agent-message" className="sr-only">Message the agent</label>
        <Textarea ref={input} id="agent-message" value={message} onValueChange={setMessage}
          maxLength={4000} rows={1} placeholder={placeholder} onKeyDown={handleKeyDown} />
        <Button type="submit" title="Send (Shift + Enter for a new line)" disabled={!connected || sending || !message.trim()}>
          {sending ? "Sending…" : "Send"}
        </Button>
      </form>
    </div>
  );
}
