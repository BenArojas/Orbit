import type { AgentModelOption, ProviderId } from "@/types/agent";

const openaiModels: readonly AgentModelOption[] = [
  { id: "gpt-6-luna", label: "GPT-6 Luna" },
  { id: "gpt-4.1-mini", label: "GPT-4.1 Mini" },
  { id: "gpt-4.1", label: "GPT-4.1" },
  { id: "gpt-4.1-nano", label: "GPT-4.1 Nano" },
];

const gatewayModels: readonly AgentModelOption[] = [
  ...openaiModels.map(({ id, label }) => ({ id: `openai/${id}`, label })),
  { id: "anthropic/claude-sonnet-4", label: "Claude Sonnet 4" },
];

export function providerModelOptions(provider: ProviderId): readonly AgentModelOption[] {
  return provider === "openai" ? openaiModels : gatewayModels;
}

export function providerModelName(provider: ProviderId, id: string, models?: readonly AgentModelOption[]): string {
  const catalogLabel = models?.find((model) => model.id === id)?.label;
  if (catalogLabel && catalogLabel !== id) return catalogLabel;
  return providerModelOptions(provider).find((model) => model.id === id)?.label ?? id;
}
