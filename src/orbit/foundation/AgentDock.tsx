import { useState } from "react";
import { Button } from "@ui-sdk/react/button";
import { Textarea } from "@ui-sdk/react/textarea";
import { useMutation } from "@tanstack/react-query";
import { agentApi } from "@/services/agentApi";
import { useAgentRuntime } from "./agent/useAgentRuntime";
import { providerDisplay } from "./agent/providerDisplay";
import type { ProviderSelection } from "@/types/agent";
import "./agent/agent.css";

export function AgentDock() {
  const [message, setMessage] = useState("");
  const [showPrivacy, setShowPrivacy] = useState(false);
  const { data } = useAgentRuntime();
  const turn = useMutation({ mutationFn: ({ message, connection }: { message: string; connection: ProviderSelection }) =>
    agentApi.turn(message, connection) });
  const connected = data?.credential === "configured";
  const provider = providerDisplay[data?.settings.connection.provider ?? "openai"].name;
  const unavailable = !connected || turn.isError || turn.data?.status === "unavailable";
  return <aside className="agent-dock" aria-label="Orbit Agent">
    <div className="dock-heading"><strong><i aria-hidden="true" />Orbit Agent</strong>
      <Button aria-expanded={showPrivacy} onClick={() => setShowPrivacy(!showPrivacy)}>Privacy</Button></div>
    <div className="dock-reading">{unavailable ? "Agent unavailable" : "Agent ready"} <span>{connected ? provider : "No provider connected"}</span></div>
    <div className="dock-conversation">
      {!connected && <div className="dock-message"><strong>Your workspace is ready.</strong><p>You can use every screen without the agent. Connect an API key in Settings to use it.</p></div>}
      {showPrivacy && <div className="dock-message"><strong>You stay in control.</strong><p>Order controls, credentials, and session secrets stay outside agent context. Messages and screenshots you explicitly send go to the selected provider.</p></div>}
      <div role="status">{turn.data && <p className="dock-message agent-answer">{turn.data.content}</p>}
        {turn.error && <p className="dock-message">Agent unavailable. You can still use Plans, Live, and alerts.</p>}</div>
    </div>
    <form className="dock-composer" data-agent-hidden="" onSubmit={(event) => {
      event.preventDefault();
      if (!event.nativeEvent.isTrusted || !connected || !data || turn.isPending || !message.trim()) return;
      turn.mutate({ message: message.trim(), connection: data.settings.connection });
      setMessage("");
    }}>
      <label htmlFor="agent-message">Message the agent</label>
      <Textarea id="agent-message" value={message} onValueChange={setMessage} maxLength={4000}
        placeholder={connected ? "Ask about a market idea." : "Connect a provider in Settings."} />
      <Button type="submit" disabled={!connected || turn.isPending || !message.trim()}>{turn.isPending ? "Sending…" : "Send"}</Button>
      {!connected && <small role="status">Messages are not sent without a provider.</small>}
    </form>
    <div className="dock-privacy">Positions {data?.settings.share_positions ? "sharing enabled" : "private"} · {connected ? "Provider terms apply" : "No data sent"}</div>
  </aside>;
}
