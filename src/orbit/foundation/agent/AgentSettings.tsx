import { useRef } from "react";
import { Toggle } from "@ui-sdk/react/toggle";
import type { CredentialStatus, MemoryLevel, ProviderId } from "@/types/agent";
import { AgentProviderSettings } from "./AgentProviderSettings";
import { providerDisplay } from "./providerDisplay";
import { useAgentKey, useAgentRuntime, useAgentSettings } from "./useAgentRuntime";
import "./agent.css";
import "./agentSettings.css";

function KeyForm({ provider, credential }: { provider: ProviderId; credential: CredentialStatus }) {
  const input = useRef<HTMLInputElement>(null);
  const key = useAgentKey(provider);
  const configured = credential === "configured";
  const disabled = credential === "unavailable";
  const label = `${providerDisplay[provider].name} API key`;
  return <form className="agent-key-form agent-credential-form" aria-labelledby="orbit-api-key-label" method="post" onSubmit={(event) => {
    event.preventDefault();
    if (!event.nativeEvent.isTrusted || !input.current) return;
    const value = input.current.value.trim();
    input.current.value = "";
    void key.change(value);
  }}>
    <div className="agent-credential-heading"><label id="orbit-api-key-label" htmlFor="orbit-api-key">{label}</label>
      {configured && <span className="agent-key-saved">Key saved</span>}
    </div>
    <div className="agent-credential-controls">
      <input id="orbit-api-key" name="api_key" ref={input} type="password" autoComplete="off" data-agent-secret=""
        placeholder={configured ? "Paste a replacement API key" : "Paste an API key"}
        required minLength={8} maxLength={512} disabled={disabled || key.pending} />
      <button type="submit" disabled={disabled || key.pending}>{configured ? "Replace key" : "Save key"}</button>
      {configured && <button type="button" disabled={key.pending}
        onClick={(event) => { if (event.nativeEvent.isTrusted) void key.change(); }}>Remove key</button>}
    </div>
    {key.error && <p role="alert">{key.error}</p>}
  </form>;
}

function parseMemoryLevel(raw: string): MemoryLevel {
  if (raw === "2") return 2;
  if (raw === "0") return 0;
  return 1;
}

export function AgentSettings() {
  const status = useAgentRuntime();
  const update = useAgentSettings();
  const preferences = status.data?.settings;
  const savedConnection = preferences?.connection;
  const provider = savedConnection?.provider ?? "openai";
  const connectionKey = JSON.stringify([provider, savedConnection?.model, savedConnection?.custom_images, savedConnection?.custom_tools]);
  const sharing = preferences?.share_positions ?? false;
  return <section className="settings-card agent-settings" data-agent-hidden="">
    <header><h2>Agent and privacy</h2>
      <p>Orbit works without an agent. Each provider’s optional API key has its own macOS Keychain entry.</p>
    </header>
    {status.data && <AgentProviderSettings key={connectionKey} status={status.data}
      pending={update.isPending} onSave={(connection) => {
        if (preferences) update.mutate({ ...preferences, connection, share_positions: false });
      }} />}
    {status.data && <KeyForm key={provider} provider={provider} credential={status.data.credential} />}
    {status.data?.credential === "unavailable" && <p role="status">macOS Keychain is unavailable.</p>}
    {status.error && <p role="status">Agent settings are unavailable. The rest of Orbit still works.</p>}
    {update.error && <p role="alert">Could not save agent settings. Check the model ID or try again. The last confirmed settings remain in effect.</p>}
    <div className="agent-privacy-controls">
      <div className="setting-row"><div><h3>Share positions with the model</h3><p>Off by default. On allows holdings and P&amp;L in model requests. Account numbers and credentials stay private.</p></div>
        <Toggle aria-label="Share positions with the model" pressed={sharing} disabled={!preferences || update.isPending}
          onPressedChange={(value) => { if (preferences) update.mutate({ ...preferences, share_positions: value }); }}>{sharing ? "On" : "Off"}</Toggle></div>
      <div className="setting-row"><div><h3>Agent memory</h3><p>Choose whether the Agent sees no trade history, overall playbook win rates, or posture-sliced behavioral guardrails and session tilt checks.</p></div>
        <select aria-label="Agent memory level" value={preferences?.memory_level ?? 1} disabled={!preferences || update.isPending}
          onChange={(event) => { if (preferences) update.mutate({ ...preferences, memory_level: parseMemoryLevel(event.target.value) }); }}>
          <option value={0}>Off (Private)</option>
          <option value={1}>Playbook statistics</option>
          <option value={2}>Behavioral edge &amp; session guardrails</option>
        </select></div>
      <p>Messages and screenshots you send go to the selected provider and, for gateways, the model host.
        {" "}<a href={providerDisplay[provider].privacy} target="_blank" rel="noreferrer">Provider data controls</a> apply.</p>
      <p>ChatGPT via Codex and Google AI Pro via Antigravity are unavailable pending OS sandbox verification.</p>
    </div>
  </section>;
}
