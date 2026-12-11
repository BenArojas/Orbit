import { useId, useState } from "react";
import type { AgentModelChoice, AgentModelOption, AgentStatus, ProviderId, ProviderSelection } from "@/types/agent";
import { AgentModelPicker } from "./AgentModelPicker";
import { providerDisplay } from "./providerDisplay";
import { providerModelName } from "./providerModelCatalog";
import { useAgentModelCatalog, useProviderModelChoices } from "./useAgentModelCatalog";

function ActiveModel({ status }: { status: AgentStatus }) {
  const { provider, model } = status.settings.connection;
  const catalog = useAgentModelCatalog(provider, false);
  const defaultModel = providerDisplay[provider].model;
  const id = model ?? defaultModel;
  const label = providerModelName(provider, id, status.credential === "configured" ? catalog.data?.items : undefined);
  return <section className="agent-active-model" aria-label="Active model">
    <h4>Active model</h4>
    <div className="agent-active-model-heading">
      <strong>{label}</strong>
      {id === defaultModel && <span className="foundation-badge">Provider default</span>}
    </div>
    <p>{providerDisplay[provider].name}</p>
    {label !== id && <code>{id}</code>}
    <ul className="agent-model-capabilities">
      <li>Screenshots {status.supports_images ? "enabled" : "off"}</li>
      <li>Market quote tool {status.supports_tools ? "enabled" : "off"}</li>
    </ul>
  </section>;
}

function ProviderField({ provider, credentials, disabled, onChange }: {
  provider: ProviderId; credentials: AgentStatus["credentials"]; disabled: boolean; onChange: (provider: ProviderId) => void;
}) {
  const id = useId();
  return <div className="agent-provider-field">
    <label htmlFor={id}>Agent provider</label>
    <select id={id} name="provider" value={provider} disabled={disabled}
      onChange={(event) => onChange(event.target.value as ProviderId)}>
      {Object.entries(providerDisplay).map(([key, { name }]) => <option key={key} value={key}>
        {name}{credentials[key as ProviderId] === "configured" ? " (key saved)" : ""}
      </option>)}
    </select>
  </div>;
}

function CustomModelField({ draft, disabled, focus, onChange }: {
  draft: ProviderSelection; disabled: boolean; focus: boolean; onChange: (model: string) => void;
}) {
  const id = useId();
  return <div className="agent-custom-model">
    <label htmlFor={id}>Custom model ID</label>
    <input id={id} name="model" type="text" value={draft.model ?? ""} maxLength={120} disabled={disabled}
      autoFocus={focus} required autoCorrect="off" autoCapitalize="none" spellCheck={false} aria-describedby={`${id}-hint`}
      onChange={(event) => onChange(event.target.value)} />
    <small id={`${id}-hint`}>{draft.provider === "openai" ? "Enter the OpenAI model ID." : "Enter the exact publisher/model ID."}</small>
  </div>;
}

function ModelCapabilities({ draft, disabled, onChange }: {
  draft: ProviderSelection; disabled: boolean; onChange: (capabilities: Partial<ProviderSelection>) => void;
}) {
  return <fieldset className="agent-override-capabilities" disabled={disabled}>
    <legend>Model capabilities</legend>
    <label><input type="checkbox" name="custom_images" checked={draft.custom_images}
      onChange={(event) => onChange({ custom_images: event.target.checked })} /> Enable screenshots</label>
    <label><input type="checkbox" name="custom_tools" checked={draft.custom_tools}
      onChange={(event) => onChange({ custom_tools: event.target.checked })} /> Enable market quote tool</label>
  </fieldset>;
}

function isCustomModel({ provider, model }: ProviderSelection, models: readonly AgentModelOption[]) {
  return model !== null && model !== providerDisplay[provider].model &&
    !models.some((option) => option.id === model);
}

function useProviderSelection(current: ProviderSelection, credentials: AgentStatus["credentials"]) {
  const [draft, setDraft] = useState(current);
  const [customMode, setCustom] = useState<boolean | null>(null);
  const [focusCustom, setFocusCustom] = useState(false);
  const catalog = useProviderModelChoices(draft.provider, credentials[draft.provider]);
  const custom = customMode ?? isCustomModel(draft, catalog.models);
  const model = draft.model?.trim() || null;
  const override = model !== null && model !== providerDisplay[draft.provider].model;
  const incompatible = catalog.models.find((option) => option.id === model && option.compatibility === "incompatible");
  const selection = { ...draft, model, custom_images: override && draft.custom_images, custom_tools: override && draft.custom_tools };
  const changed = selection.provider !== current.provider || selection.model !== current.model ||
    selection.custom_images !== current.custom_images || selection.custom_tools !== current.custom_tools;
  function update(patch: Partial<ProviderSelection>) { setDraft((previous) => ({ ...previous, ...patch })); }
  function changeModel(value: string | null) { update({ model: value, custom_images: false, custom_tools: false }); }
  function selectProvider(provider: ProviderId) {
    setCustom(false);
    setFocusCustom(false);
    catalog.setOpen(false);
    update({ provider, model: null, custom_images: false, custom_tools: false });
  }
  function selectModel(choice: AgentModelChoice) {
    setCustom(choice.kind === "custom");
    setFocusCustom(choice.kind === "custom");
    if (choice.kind === "custom" && custom) return;
    changeModel(choice.kind === "suggestion" ? choice.id : null);
  }
  return { draft, custom, focusCustom, selection, override, ready: changed && !incompatible && (!custom || model !== null),
    update, changeModel, selectProvider, selectModel, catalog, incompatible };
}

export function AgentProviderSettings({ status, pending, onSave }: {
  status: AgentStatus; pending: boolean; onSave: (value: ProviderSelection) => void;
}) {
  const connection = useProviderSelection(status.settings.connection, status.credentials);
  const { draft, custom, selection } = connection;
  return <section className="agent-connection" aria-label="Agent connection">
    <h3>Agent connection</h3>
    <div className="agent-connection-grid">
      <form className="agent-provider-form" aria-label="Provider and model" method="post" onSubmit={(event) => {
        event.preventDefault();
        if (event.nativeEvent.isTrusted && connection.ready && !pending) onSave(selection);
      }}>
        <div className="agent-provider-fields">
          <ProviderField provider={draft.provider} credentials={status.credentials} disabled={pending} onChange={connection.selectProvider} />
          <AgentModelPicker key={draft.provider} provider={draft.provider} model={draft.model} custom={custom} disabled={pending}
            onSelect={connection.selectModel} onOpen={connection.catalog.setOpen} catalog={connection.catalog.models}
            catalogMessage={connection.catalog.message} retryCatalog={connection.catalog.retry} />
          {custom && <CustomModelField draft={draft} disabled={pending} focus={connection.focusCustom} onChange={connection.changeModel} />}
        </div>
        {connection.override && <ModelCapabilities draft={draft} disabled={pending} onChange={connection.update} />}
        {connection.incompatible && <p role="status">{connection.incompatible.reason ?? "Orbit cannot use this model for conversations."}</p>}
        <small>Changing the connection turns position sharing off.</small>
        <button type="submit" disabled={pending || !connection.ready}>Save provider and model</button>
      </form>
      <ActiveModel status={status} />
    </div>
  </section>;
}
