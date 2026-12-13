import type { AgentModelOption, AgentStatus, ModelReadiness, ProviderId } from "@/types/agent";
import { providerDisplay } from "../providerDisplay";

function validDate(value?: string | null): value is string {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value) || value.startsWith("0000")) return false;
  const parsed = new Date(value + "T00:00:00Z");
  return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value;
}

export function todayUtcDate(): string {
  return new Date().toISOString().slice(0, 10);
}

export function checkedOption(status: AgentStatus, provider: ProviderId, id: string,
  option?: AgentModelOption, today = todayUtcDate()): AgentModelOption {
  const saved = status.settings.connection.provider === provider && status.readiness?.effective_model === id
    ? status.readiness : null;
  const policy = status.model_policy;
  const direct = provider === "openai";
  const family = direct ? id : id.startsWith("openai/") ? id.slice(7) : "";
  const banned = policy?.non_chat_prefixes.some(prefix => family.startsWith(prefix));
  const published = direct ? policy?.openai_retirements[id] : null;
  const date = [published, option?.retirement_date, saved?.retirement_date].filter(validDate).sort()[0] ?? null;
  const expired = date && date <= today;
  const blocked = expired || banned || saved?.state === "unavailable" || option?.compatibility === "incompatible";
  const reason = expired ? `This model retired on ${date} and is no longer available.`
    : option?.reason ?? (blocked ? "Unavailable for Orbit conversations." : null);
  return { id, label: option?.label ?? id, retirement_date: date, reason,
    compatibility: blocked ? "incompatible" : option?.compatibility ?? "unknown" };
}

export function resolveReadiness(status: AgentStatus, cachedItems?: readonly AgentModelOption[]): ModelReadiness | null {
  const { provider, model } = status.settings.connection;
  const effective = model ?? providerDisplay[provider].model;
  const base = status.readiness?.effective_model === effective ? status.readiness : null;
  const entry = cachedItems?.find(option => option.id === effective);
  const checked = checkedOption(status, provider, effective, entry);
  const unavailable = checked.compatibility === "incompatible" || (cachedItems && !entry);
  const state = unavailable ? "unavailable" : checked.retirement_date ? "retiring" : base?.state;
  return state ? { effective_model: effective, state, retirement_date: checked.retirement_date ?? null,
    replacement_candidate: base?.replacement_candidate ?? null } : null;
}
