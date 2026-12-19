import type { ReviewSelection } from "@/types/agentReview";

const reviewQuestions = {
  setup: ["Which rules did this setup meet?", "What’s missing or unclear?", "What would change the assessment?"],
  chart: ["What does the last completed bar tell me?", "Which chart rule matters here?", "What can’t we confirm yet?"],
  plan: ["How does this plan size the trade?", "What could make the risk higher?", "What should I double-check?"],
  scenario: ["Walk me through these branches.", "What triggers the next step?", "Where could this scenario break down?"],
};

const workspaceQuestions: Record<string, string[]> = {
  "/plans": ["How do entry and stop affect position size?", "What makes a good exit plan?", "When would I use a trigger?"],
  "/live": ["How do I check whether a trade still fits my plan?", "Why might my fill differ from my limit?", "What does unrealized P&L mean?"],
  "/review": ["How do I review a losing trade?", "What can win rate hide?", "How do I spot a recurring mistake?"],
};

export function agentStarters(path: string, symbol?: string, kind?: ReviewSelection["kind"]) {
  if (kind) return { title: "Ask about this review", questions: reviewQuestions[kind] };
  if (symbol) return {
    title: `Explore ${symbol}`,
    questions: ["How would I check the trend?", "What would confirm a breakout?", "How can I compare this stock with its sector?"],
  };
  return {
    title: "What would you like to understand?",
    questions: workspaceQuestions[path] ?? ["How do I read a setup?", "What makes a breakout convincing?", "Why compare a stock with its sector?"],
  };
}
