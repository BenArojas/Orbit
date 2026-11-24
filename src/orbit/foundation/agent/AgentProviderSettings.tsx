import { useState } from "react";
import type { AgentStatus, ProviderId, ProviderSelection } from "@/types/agent";
import { providerDisplay } from "./providerDisplay";

export function AgentProviderSettings({ status, pending, onSave }: {
  status: AgentStatus; pending: boolean; onSave: (value: ProviderSelection) => void;
}) {
  const current = status.settings.connection;
  const [draft, setDraft] = useState(current);
  const model = draft.model?.trim() || null;
  const custom = model !== null && model !== providerDisplay[draft.provider].model;
  const selection = { ...draft, model, custom_images: custom && draft.custom_images, custom_tools: custom && draft.custom_tools };
  const changed = JSON.stringify(selection) !== JSON.stringify(current);
  return <form className="agent-key-form" aria-label="Agent connection" method="post" onSubmit={(event) => {
    event.preventDefault();
    if (event.nativeEvent.isTrusted && changed && !pending) onSave(selection);
  }}>
    <label htmlFor="orbit-provider">Agent provider</label>
    <select id="orbit-provider" name="provider" value={draft.provider} disabled={pending} onChange={(event) =>
      setDraft({ provider: event.target.value as ProviderId, model: null, custom_images: false, custom_tools: false })}>
      {Object.entries(providerDisplay).map(([id, { name }]) => <option key={id} value={id}>
        {name}{status.credentials[id as ProviderId] === "configured" ? " (key saved)" : ""}
      </option>)}
    </select>
    <label htmlFor="orbit-model">Model ID (optional)</label>
    <input id="orbit-model" name="model" type="text" value={draft.model ?? ""} maxLength={120} disabled={pending}
      autoCorrect="off" autoCapitalize="none" spellCheck={false} aria-describedby="orbit-model-hint"
      onChange={(event) => setDraft({ ...draft, model: event.target.value, custom_images: false, custom_tools: false })} />
    <small id="orbit-model-hint">Default: {providerDisplay[draft.provider].model}. Enter an exact model ID to override it.</small>
    {custom && <fieldset disabled={pending}><legend>Custom model capabilities (not verified by Orbit)</legend>
      <label><input type="checkbox" name="custom_images" checked={draft.custom_images}
        onChange={(event) => setDraft({ ...draft, custom_images: event.target.checked })} /> Enable screenshots</label>{" "}
      <label><input type="checkbox" name="custom_tools" checked={draft.custom_tools}
        onChange={(event) => setDraft({ ...draft, custom_tools: event.target.checked })} /> Enable market quote tool</label>
    </fieldset>}
    <button type="submit" disabled={pending || !changed}>Save provider and model</button>
    <small>Changing the connection turns position sharing off. Active: {providerDisplay[current.provider].name} · {current.model ?? providerDisplay[current.provider].model}.
      {" "}Screenshots {status.supports_images ? "enabled" : "off"} · Market quote tool {status.supports_tools ? "enabled" : "off"}.</small>
  </form>;
}
