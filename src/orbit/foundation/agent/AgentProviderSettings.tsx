import { useId, useState } from "react";
import type { AgentModelChoice, AgentModelOption, AgentStatus, ModelReadiness, ProviderId, ProviderSelection } from "@/types/agent";
import { AgentModelPicker } from "./AgentModelPicker";
import { providerDisplay } from "./providerDisplay";
import { providerModelName } from "./providerModelCatalog";
import { useAgentModelCatalog, useProviderModelChoices } from "./useAgentModelCatalog";
import { checkedOption, resolveReadiness, todayUtcDate } from "./domain/modelReadiness";

function ActiveModel({ status, unavailable }: { status: AgentStatus; unavailable: boolean }) {
  const { provider, model } = status.settings.connection;
  const catalog = useAgentModelCatalog(provider, false);
  const defaultModel = providerDisplay[provider].model;
  const id = model ?? defaultModel;
  const label = providerModelName(provider, id, status.credential === "configured" ? catalog.data?.items : undefined);
  return <section className="agent-active-model" aria-label="Active model">
    <h4>Active model</h4>
    <div className="agent-active-model-heading">
      <strong>{label}</strong>
      {model === null && <span className="foundation-badge">Provider default</span>}
    </div>
    <p>{providerDisplay[provider].name}</p>
    {label !== id && <code>{id}</code>}
    <ul className="agent-model-capabilities">
      <li>Screenshots {!unavailable && status.supports_images ? "enabled" : "off"}</li>
      <li>Market quote tool {!unavailable && status.supports_tools ? "enabled" : "off"}</li>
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

function readinessNoticeText(readiness: ModelReadiness): string | null {
  const { effective_model: model, state, retirement_date: date, replacement_candidate: candidate } = readiness;
  const suggestion = candidate
    ? ` Provider candidate ${candidate} has not yet been verified for full Orbit chat, screenshot, and tool support. Choose a model in the Model picker and save to switch.`
    : " Choose another model in the Model picker and save to switch.";
  if (state === "retiring") {
    return date
      ? `Active model ${model} is scheduled to retire on ${date}.${suggestion}`
      : `Active model ${model} is retiring.${suggestion}`;
  }
  if (state === "unavailable") {
    return date && date <= todayUtcDate()
      ? `Active model ${model} retired on ${date} and is unavailable.${suggestion}`
      : `Active model ${model} is unavailable for Orbit conversations.${suggestion}`;
  }
  return null;
}

function ModelReadinessNotice({ readiness, showCandidate, drafted, pending, onSelectCandidate }: {
  readiness?: ModelReadiness | null; showCandidate: boolean; drafted: boolean; pending: boolean; onSelectCandidate: (candidate: string) => void;
}) {
  const message = readiness ? readinessNoticeText(readiness) : null;
  if (!readiness || !message) return null;
  const candidate = showCandidate ? readiness.replacement_candidate : null;
  return <div className={`agent-readiness-notice agent-readiness-${readiness.state}`} role="status">
    <p>{message}</p>
    {candidate && <button type="button" disabled={pending || drafted} onClick={() => onSelectCandidate(candidate)}>
      {drafted ? `${candidate} selected` : `Select ${candidate}`}
    </button>}
  </div>;
}

function isCustomModel({ provider, model }: ProviderSelection, models: readonly AgentModelOption[]) {
  return model !== null && (model === providerDisplay[provider].model ||
    !models.some((option) => option.id === model));
}

function checkDraft(status: AgentStatus, draft: ProviderSelection, models: readonly AgentModelOption[]) {
  const current = status.settings.connection;
  const model = draft.model?.trim() || null;
  const override = model !== null && model !== (draft.provider === "openai" ? "gpt-4.1-mini" : "openai/gpt-4.1-mini");
  const effectiveDraft = model ?? providerDisplay[draft.provider].model;
  const item = checkedOption(status, draft.provider, effectiveDraft, models.find(option => option.id === effectiveDraft));
  const blocked = item.compatibility === "incompatible" ? item.reason : null;
  const warning = { blocked, retiring: blocked ? null : item.retirement_date };
  const selection = { ...draft, model };
  const changed = selection.provider !== current.provider || selection.model !== current.model ||
    selection.custom_images !== current.custom_images || selection.custom_tools !== current.custom_tools;
  return { model, override, selection, changed, effectiveDraft, warning };
}

function useProviderSelection(status: AgentStatus) {
  const { connection: current } = status.settings;
  const { credentials } = status;
  const [draft, setDraft] = useState(current);
  const [customMode, setCustom] = useState<boolean | null>(null);
  const [focusCustom, setFocusCustom] = useState(false);
  const catalog = useProviderModelChoices(draft.provider, credentials[draft.provider]);
  const custom = customMode ?? isCustomModel(draft, catalog.models);
  const check = checkDraft(status, draft, catalog.models);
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
  function selectReplacement(candidate: string) {
    if (draft.provider !== current.provider) return;
    const inCatalog = catalog.models.some((option) => option.id === candidate);
    setCustom(null);
    setFocusCustom(!inCatalog);
    catalog.setOpen(false);
    changeModel(candidate);
  }
  return { draft, custom, focusCustom, ...check,
    ready: check.changed && !check.warning.blocked && (!custom || check.model !== null),
    update, changeModel, selectProvider, selectModel, selectReplacement, catalog };
}

export function AgentProviderSettings({ status, pending, onSave }: {
  status: AgentStatus; pending: boolean; onSave: (value: ProviderSelection) => void;
}) {
  const savedProvider = status.settings.connection.provider;
  const savedCatalog = useAgentModelCatalog(savedProvider, false);
  const readiness = resolveReadiness(status, status.credential === "configured" ? savedCatalog.data?.items : undefined);
  const connection = useProviderSelection(status);
  const { draft, custom, selection, warning } = connection;
  const sameProvider = draft.provider === savedProvider;
  const candidate = readiness?.replacement_candidate ?? null;
  const candidateDrafted = sameProvider && candidate !== null && selection.model === candidate;
  return <section className="agent-connection" aria-label="Agent connection">
    <h3>Agent connection</h3>
    <ModelReadinessNotice readiness={readiness} showCandidate={sameProvider} drafted={candidateDrafted}
      pending={pending} onSelectCandidate={connection.selectReplacement} />
    <div className="agent-connection-grid">
      <form className="agent-provider-form" aria-label="Provider and model" method="post" onSubmit={(event) => {
        event.preventDefault();
        if (event.nativeEvent.isTrusted && connection.ready && !pending) onSave(selection);
      }}>
        <div className="agent-provider-fields">
          <ProviderField provider={draft.provider} credentials={status.credentials} disabled={pending} onChange={connection.selectProvider} />
          <AgentModelPicker key={draft.provider} status={status} provider={draft.provider} model={draft.model} custom={custom} disabled={pending}
            onSelect={connection.selectModel} onOpen={connection.catalog.setOpen} catalog={connection.catalog.models}
            catalogMessage={connection.catalog.message} retryCatalog={connection.catalog.retry} />
          {custom && <CustomModelField draft={draft} disabled={pending} focus={connection.focusCustom} onChange={connection.changeModel} />}
        </div>
        {connection.override ? <ModelCapabilities draft={draft} disabled={pending} onChange={connection.update} />
          : connection.changed && !warning.blocked && <small>This selection enables screenshots and the market quote tool.</small>}
        {connection.changed && warning.blocked && <p role="status">{warning.blocked}</p>}
        {connection.changed && warning.retiring && <p role="status">Selected model {connection.effectiveDraft} is scheduled to retire on {warning.retiring}.</p>}
        <small>Changing the connection turns position sharing off.</small>
        <button type="submit" disabled={pending || !connection.ready}>Save provider and model</button>
      </form>
      <ActiveModel status={status} unavailable={readiness?.state === "unavailable"} />
    </div>
  </section>;
}
