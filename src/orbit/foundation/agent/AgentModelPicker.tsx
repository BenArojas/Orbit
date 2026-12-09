import { useId, useRef, useState } from "react";
import { Combobox } from "@base-ui/react/combobox";
import { Check, ChevronDown, Search } from "lucide-react";
import type { AgentModelChoice, ProviderId } from "@/types/agent";
import { providerDisplay } from "./providerDisplay";
import { providerModelName, providerModelOptions } from "./providerModelCatalog";

const DEFAULT = ":default";
const CUSTOM = ":custom";

function modelChoice(value: string): AgentModelChoice {
  if (value === DEFAULT) return { kind: "default" };
  if (value === CUSTOM) return { kind: "custom" };
  return { kind: "suggestion", id: value };
}

function optionLabel(provider: ProviderId, value: string) {
  if (value === DEFAULT) return "Provider default";
  if (value === CUSTOM) return "Enter custom model ID";
  return providerModelName(provider, value);
}

function ModelOption({ provider, value }: { provider: ProviderId; value: string }) {
  const description = value === DEFAULT ? providerModelName(provider, providerDisplay[provider].model) : value;
  return <Combobox.Item className="agent-model-option" value={value}>
    <span><strong>{optionLabel(provider, value)}</strong>{value !== CUSTOM && <small>{description}</small>}</span>
    <Combobox.ItemIndicator><Check size={15} aria-hidden="true" /></Combobox.ItemIndicator>
  </Combobox.Item>;
}

function ModelPopup({ provider, hasMatches, portal }: {
  provider: ProviderId; hasMatches: boolean; portal: React.RefObject<HTMLDivElement | null>;
}) {
  const input = useRef<HTMLInputElement>(null);
  return <Combobox.Portal container={portal}>
    <Combobox.Positioner className="agent-model-positioner" positionMethod="fixed" align="start" sideOffset={6} collisionPadding={12}>
      <Combobox.Popup className="agent-model-popup" initialFocus={input}>
        <div className="agent-model-search"><Search size={15} aria-hidden="true" />
          <Combobox.Input ref={input} aria-label="Search models" placeholder="Search by model name or ID" spellCheck={false} /></div>
        <Combobox.Status>{hasMatches ? "Suggested models" : "No suggested models match"}</Combobox.Status>
        <Combobox.List className="agent-model-list">{(id: string) => <ModelOption key={id} provider={provider} value={id} />}</Combobox.List>
      </Combobox.Popup>
    </Combobox.Positioner>
  </Combobox.Portal>;
}

export function AgentModelPicker({ provider, model, custom, disabled, onSelect }: {
  provider: ProviderId; model: string | null; custom: boolean; disabled: boolean; onSelect: (choice: AgentModelChoice) => void;
}) {
  const portal = useRef<HTMLDivElement>(null);
  const [query, setQuery] = useState("");
  const id = useId();
  const providerDefault = providerDisplay[provider].model;
  const modelOverride = model === providerDefault ? null : model;
  const selected = custom ? CUSTOM : modelOverride ?? DEFAULT;
  const value = selected === DEFAULT ? `Provider default · ${providerModelName(provider, providerDefault)}` : optionLabel(provider, selected);
  const suggestions = providerModelOptions(provider).filter(({ id }) => id !== providerDefault);
  const term = query.trim().toLowerCase();
  const matches = suggestions.filter(({ id, label }) => `${label} ${id}`.toLowerCase().includes(term));
  const options = [DEFAULT, ...suggestions.map(({ id }) => id), CUSTOM];
  const filtered = term ? [...matches.map(({ id }) => id), DEFAULT, CUSTOM] : options;
  return <div className="agent-model-picker" ref={portal}>
    <span className="agent-setting-label" id={id}>Model</span>
    <Combobox.Root items={options} filteredItems={filtered} value={selected} disabled={disabled}
      inputValue={query} onInputValueChange={setQuery} autoHighlight={!!term}
      itemToStringLabel={(option) => optionLabel(provider, option)}
      onOpenChange={(open) => { if (!open) setQuery(""); }}
      onValueChange={(option) => { if (option) onSelect(modelChoice(option)); }}>
      <Combobox.Trigger className="agent-model-trigger" aria-labelledby={`${id} ${id}-value`}>
        <span id={`${id}-value`}>{value}</span><ChevronDown size={15} aria-hidden="true" />
      </Combobox.Trigger>
      <ModelPopup provider={provider} hasMatches={!!matches.length} portal={portal} />
    </Combobox.Root>
  </div>;
}
