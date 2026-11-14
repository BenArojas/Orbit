import { useState } from "react";
import { Button } from "@ui-sdk/react/button";
import { Textarea } from "@ui-sdk/react/textarea";
import { useFoundationPreferences } from "./preferences";

export function AgentDock() {
  const [message, setMessage] = useState("");
  const [showPrivacy, setShowPrivacy] = useState(false);
  const sharePositions = useFoundationPreferences((state) => state.sharePositions);
  return <aside className="agent-dock" aria-label="Orbit Agent">
    <div className="dock-heading"><strong><i aria-hidden="true" />Orbit Agent</strong>
      <Button aria-expanded={showPrivacy} onClick={() => setShowPrivacy(!showPrivacy)}>Privacy</Button></div>
    <div className="dock-reading">Agent unavailable <span>No provider connected</span></div>
    <div className="dock-conversation">
      <div className="dock-message"><strong>Your workspace is ready.</strong><p>You can use every screen without the agent. Provider connection arrives in the agent phase.</p></div>
      {showPrivacy && <div className="dock-message"><strong>You stay in control.</strong><p>Order controls, credentials, and session secrets stay outside agent context. The bridge can navigate and suggest idea notes. It cannot trade, change guardrails, or send keys.</p></div>}
      <p className="dock-empty">Ideas in your own words.<br />Decisions in your hands.</p>
    </div>
    <div className="dock-composer" data-agent-hidden="">
      <label htmlFor="agent-message">Message the agent</label>
      <Textarea id="agent-message" value={message} onValueChange={setMessage} placeholder="Connect a provider in a later phase to discuss an idea." />
      <Button disabled>Send</Button>
      <small role="status">Messages are not sent while the agent is unavailable.</small>
    </div>
    <div className="dock-privacy">Positions {sharePositions ? "sharing enabled" : "private"} · No data sent</div>
  </aside>;
}
