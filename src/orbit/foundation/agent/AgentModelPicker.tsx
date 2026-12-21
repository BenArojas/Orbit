import { memo, useId, useMemo, useRef, useState } from "react";
import { Combobox } from "@base-ui/react/combobox";
import { Check, ChevronDown, Search } from "lucide-react";
import type { AgentModelChoice, AgentModelOption, AgentStatus, ProviderId } from "@/types/agent";
import { checkedOption, todayUtcDate } from "./domain/modelReadiness";
import { providerDisplay } from "./providerDisplay";
import { providerModelName } from "./providerModelCatalog";

const DEFAULT = ":default";
const CUSTOM = ":custom";
const MAX_VISIBLE_MODELS = 100;

function modelChoice(value: string): AgentModelChoice {
  if (value === DEFAULT) return { kind: "default" };
  if (value === CUSTOM) return { kind: "custom" };
  return { kind: "suggestion", id: value };
}

function optionLabel(provider: ProviderId, value: string, optionById: ReadonlyMap<string, AgentModelOption>) {
  if (value === DEFAULT) return "Provider default";
  if (value === CUSTOM) return "Enter custom model ID";
  return optionById.get(value)?.label ?? providerModelName(provider, value);
}

const ModelOption = memo(function ModelOption({ provider, value, option, defaultLabel }: {
  provider: ProviderId; value: string; option?: AgentModelOption; defaultLabel: string;
}) {
  const label = value === DEFAULT ? "Provider default" : value === CUSTOM ? "Enter custom model ID" : option?.label ?? providerModelName(provider, value);
  const description = value === DEFAULT ? defaultLabel : value;
  const retirementDate = option?.retirement_date;
  const incompatible = option?.compatibility === "incompatible";
  const reason = option?.reason ?? "Unavailable for Orbit conversations.";
  return <Combobox.Item className="agent-model-option" value={value} disabled={incompatible}>
    <span><strong>{label}</strong>{value !== CUSTOM && <small>{description}</small>}
      {incompatible && <small className="agent-model-incompatible">Incompatible · {reason}</small>}
      {!incompatible && retirementDate && <small className="agent-model-incompatible">Retiring {retirementDate}</small>}
    </span>
    <Combobox.ItemIndicator><Check size={15} aria-hidden="true" /></Combobox.ItemIndicator>
  </Combobox.Item>;
});

function ModelPopup({ provider, optionById, defaultLabel, message, noMatches, truncatedNote, retry, portal }: {
  provider: ProviderId; optionById: ReadonlyMap<string, AgentModelOption>; defaultLabel: string;
  message: string; noMatches: boolean; truncatedNote: string | null; retry?: () => void;
  portal: React.RefObject<HTMLDivElement | null>;
}) {
  const input = useRef<HTMLInputElement>(null);
  return <Combobox.Portal container={portal}>
    <Combobox.Positioner className="agent-model-positioner" positionMethod="fixed" align="start" sideOffset={6} collisionPadding={12}>
      <Combobox.Popup className="agent-model-popup" initialFocus={input}>
        <div className="agent-model-search"><Search size={15} aria-hidden="true" />
          <Combobox.Input ref={input} aria-label="Search models" placeholder="Search by model name or ID" spellCheck={false} /></div>
        <div className="agent-model-catalog-status">
          <Combobox.Status>{message}{noMatches && " No matching models."}{truncatedNote && ` ${truncatedNote}`}</Combobox.Status>
          {retry && <button type="button" onClick={retry}>Retry catalog</button>}
        </div>
        <Combobox.List className="agent-model-list">{(id: string) =>
          <ModelOption key={id} provider={provider} value={id} option={optionById.get(id === DEFAULT ? providerDisplay[provider].model : id)} defaultLabel={defaultLabel} />}
        </Combobox.List>
      </Combobox.Popup>
    </Combobox.Positioner>
  </Combobox.Portal>;
}

function useModelOptions(status: AgentStatus, provider: ProviderId, catalog: readonly AgentModelOption[]) {
  const providerDefault = providerDisplay[provider].model;
  const today = todayUtcDate();
  return useMemo(() => {
    const options = new Map(catalog.map(item => {
      const label = providerModelName(provider, item.id, [item]);
      return [item.id, checkedOption(status, provider, item.id, { ...item, label }, today)] as const;
    }));
    if (!options.has(providerDefault)) {
      const fallback = { id: providerDefault, label: providerModelName(provider, providerDefault) };
      options.set(providerDefault, checkedOption(status, provider, providerDefault, fallback, today));
    }
    return options;
  }, [catalog, provider, providerDefault, status, today]);
}

function useModelFilter(catalog: readonly AgentModelOption[], providerDefault: string,
  query: string, selected: string, optionById: ReadonlyMap<string, AgentModelOption>) {
  const suggestions = useMemo(() => catalog.filter((item) => item.id !== providerDefault), [catalog, providerDefault]);
  const term = query.trim().toLowerCase();
  const allMatches = useMemo(() => term
    ? suggestions.filter(({ id: modelId, label }) => `${label} ${modelId}`.toLowerCase().includes(term))
    : suggestions, [suggestions, term]);
  const visibleMatches = useMemo(() => allMatches.slice(0, MAX_VISIBLE_MODELS), [allMatches]);
  const options = useMemo(() => [DEFAULT, ...suggestions.map((item) => item.id), CUSTOM], [suggestions]);
  const filtered = useMemo(() => {
    const ids = visibleMatches.map((item) => item.id);
    if (selected !== DEFAULT && selected !== CUSTOM && optionById.has(selected) && !ids.includes(selected) && !term) {
      ids.unshift(selected);
    }
    return term ? [...ids, DEFAULT, CUSTOM] : [DEFAULT, ...ids, CUSTOM];
  }, [visibleMatches, selected, optionById, term]);
  const truncatedNote = allMatches.length > MAX_VISIBLE_MODELS
    ? `Showing first ${MAX_VISIBLE_MODELS} of ${allMatches.length} models — type to narrow.` : null;
  return { options, filtered, truncatedNote, noMatches: !!term && !allMatches.length };
}

export function AgentModelPicker({ status, provider, model, custom, disabled, onSelect, onOpen, catalog, catalogMessage, retryCatalog }: {
  status: AgentStatus; provider: ProviderId; model: string | null; custom: boolean; disabled: boolean; onSelect: (choice: AgentModelChoice) => void;
  onOpen: (open: boolean) => void; catalog: readonly AgentModelOption[]; catalogMessage: string; retryCatalog?: () => void;
}) {
  const portal = useRef<HTMLDivElement>(null);
  const [query, setQuery] = useState("");
  const id = useId();
  const providerDefault = providerDisplay[provider].model;
  const optionById = useModelOptions(status, provider, catalog);
  const defaultLabel = optionById.get(providerDefault)?.label ?? providerModelName(provider, providerDefault);
  const modelOverride = model === providerDefault ? null : model;
  const selected = custom ? CUSTOM : modelOverride ?? DEFAULT;
  const value = selected === DEFAULT ? `Provider default · ${defaultLabel}` : optionLabel(provider, selected, optionById);
  const { options, filtered, truncatedNote, noMatches } = useModelFilter(catalog, providerDefault, query, selected, optionById);
  return <div className="agent-model-picker" ref={portal}>
    <span className="agent-setting-label" id={id}>Model</span>
    <Combobox.Root items={options} filteredItems={filtered} value={selected} disabled={disabled}
      inputValue={query} onInputValueChange={setQuery} autoHighlight={!!query.trim()}
      itemToStringLabel={(option) => optionLabel(provider, option, optionById)}
      onOpenChange={(open) => { onOpen(open); if (!open) setQuery(""); }}
      onValueChange={(option) => { if (option) onSelect(modelChoice(option)); }}>
      <Combobox.Trigger className="agent-model-trigger" aria-labelledby={`${id} ${id}-value`}>
        <span id={`${id}-value`}>{value}</span><ChevronDown size={15} aria-hidden="true" />
      </Combobox.Trigger>
      <ModelPopup provider={provider} optionById={optionById} defaultLabel={defaultLabel} message={catalogMessage}
        noMatches={noMatches} truncatedNote={truncatedNote} retry={retryCatalog} portal={portal} />
    </Combobox.Root>
  </div>;
}
