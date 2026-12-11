import { useState, type FormEvent } from "react";
import { Button } from "@ui-sdk/react/button";
import type { AgentStatus, ProviderId } from "@/types/agent";
import { providerDisplay } from "../agent/providerDisplay";
import { useConfigureGettingStartedAgent } from "./useConfigureGettingStartedAgent";

const providers: ProviderId[] = ["openai", "openrouter", "vercel"];
const keyLink: Record<ProviderId, string> = {
  openai: "https://platform.openai.com/api-keys",
  openrouter: "https://openrouter.ai/settings/keys",
  vercel: "https://vercel.com/docs/ai-gateway/authentication-and-byok/authentication",
};

export function AgentSetupStep({ status, unavailable, reload, onReady, onDemo, onDismiss }: {
  status: AgentStatus | undefined; unavailable: boolean; reload: () => void;
  onReady: () => void; onDemo: () => void; onDismiss: () => void;
}) {
  const [provider, setProvider] = useState(status?.settings.connection.provider ?? "openai");
  const [key, setKey] = useState("");
  const { connect, saving, error } = useConfigureGettingStartedAgent(status, onReady);
  const credential = status?.credentials?.[provider]
    ?? (status?.settings.connection.provider === provider ? status?.credential : undefined);
  const saved = credential === "configured";
  const canSave = !!status && credential !== "unavailable" && (saved || !!key.trim()) && !saving;
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!event.nativeEvent.isTrusted || !canSave) return;
    const value = key.trim();
    setKey("");
    void connect(provider, value);
  }
  return <section className="foundation-card first-run-card" aria-labelledby="setup-agent-title">
    <h2 id="setup-agent-title">Set up the Agent</h2>
    <p>Choose a provider. Orbit will use its default model for a new connection.</p>
    <form className="first-run-form" onSubmit={submit} data-agent-hidden="">
      <div className="first-run-fields">
        <label>Agent provider<select value={provider} disabled={saving} onChange={(event) => {
          setProvider(event.currentTarget.value as ProviderId); setKey("");
        }}>{providers.map((name) => <option key={name} value={name}>{providerDisplay[name].name}</option>)}</select></label>
        <div className="first-run-model"><span>Model</span><strong>{saved && status?.settings.connection.provider === provider
          ? status.settings.connection.model || `Provider default · ${providerDisplay[provider].model}`
          : `Provider default · ${providerDisplay[provider].model}`}</strong></div>
      </div>
      {saved ? <p role="status">API key saved in macOS Keychain.</p> : <label>{providerDisplay[provider].name} API key
        <input type="password" placeholder="Paste your API key" autoComplete="off" spellCheck={false} maxLength={512}
          value={key} disabled={saving} onChange={(event) => setKey(event.currentTarget.value)} />
      </label>}
      <div className="first-run-key-note"><span>New connections start with position sharing off.</span>
        {!saved && <a href={keyLink[provider]} target="_blank" rel="noreferrer">Get an API key</a>}</div>
      {(unavailable || error || credential === "unavailable") && <p role="alert">
        {error || "The Agent connection is unavailable."} {!status && <Button onClick={reload} type="button">Retry</Button>}
      </p>}
      <div className="first-run-actions">
        <Button className="first-run-primary" type="submit" disabled={!canSave}>{saving ? "Saving…" : saved ? "Continue with saved key" : "Save key and continue"}</Button>
        <Button type="button" onClick={onDemo} disabled={saving}>Try a demo</Button>
      </div>
    </form>
    <Button className="first-run-link" type="button" onClick={onDismiss} disabled={saving}>Explore on my own</Button>
  </section>;
}
