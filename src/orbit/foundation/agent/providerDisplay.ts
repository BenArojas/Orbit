import type { ProviderId } from "@/types/agent";

export const providerDisplay: Record<ProviderId, { name: string; model: string; privacy: string }> = {
  openai: { name: "OpenAI", model: "gpt-6-luna", privacy: "https://platform.openai.com/docs/guides/your-data" },
  openrouter: { name: "OpenRouter", model: "openai/gpt-6-luna", privacy: "https://openrouter.ai/docs/guides/privacy/data-collection" },
  vercel: { name: "Vercel AI Gateway", model: "openai/gpt-6-luna", privacy: "https://vercel.com/docs/ai-gateway/capabilities/zdr" },
};
