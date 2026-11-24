import type { ProviderId } from "@/types/agent";

export const providerDisplay: Record<ProviderId, { name: string; model: string; privacy: string }> = {
  openai: { name: "OpenAI", model: "gpt-4.1-mini", privacy: "https://platform.openai.com/docs/guides/your-data" },
  openrouter: { name: "OpenRouter", model: "openai/gpt-4.1-mini", privacy: "https://openrouter.ai/docs/guides/privacy/data-collection" },
  vercel: { name: "Vercel AI Gateway", model: "openai/gpt-4.1-mini", privacy: "https://vercel.com/docs/ai-gateway/capabilities/zdr" },
};
