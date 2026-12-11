import type { GuideTopic } from "@/types/guide";

export const AGENT_SAFETY_TOPICS: readonly GuideTopic[] = [
  {
    id: "agent-provider-and-keychain",
    section: "agent",
    title: "Agent providers, models, and macOS Keychain",
    summary: "Orbit works fully without an AI provider. Optional API keys live strictly in macOS Keychain, isolated per provider.",
    keywords: ["agent", "openai", "openrouter", "vercel", "gateway", "api key", "keychain", "model", "catalog", "search", "ask agent", "offline", "fallback"],
    steps: [
      "Open Settings → Agent and privacy (or the first-run Get started card in Ideas), pick OpenAI, OpenRouter, or Vercel AI Gateway, and save that provider's API key in macOS Keychain.",
      "Open the Model picker to search the provider's full live model catalog loaded through the local backend; models incompatible with Orbit text conversations are visibly marked and disabled, and you can still enter a custom model ID.",
      "Open the Agent dock from the top bar—or click Ask Agent inside Matching tickers to pre-fill the selected ticker's playbook rules and price history coverage—anytime.",
      "If a key is missing or quota fails, Plans, Live, guardrails, and alerts continue working without falling back to another provider.",
    ],
    callouts: [
      {
        tone: "safety",
        label: "Position sharing is off by default",
        body: "Holdings and P&L are excluded from model prompts unless you explicitly turn Share positions on. Switching provider or model automatically resets position sharing back to off.",
      },
      {
        tone: "limit",
        label: "Codex and Antigravity CLIs stay disabled",
        body: "Subscription CLIs remain unavailable until OS-level macOS sandbox verification passes.",
      },
    ],
    openIn: { label: "Agent settings", to: "/settings" },
  },
  {
    id: "screenshot-freshness-and-drafts",
    section: "agent",
    visual: "agent-boundary",
    title: "Screenshot freshness check and 3-plan thesis drafts",
    summary: "Drop a chart screenshot in the Agent dock to verify freshness against a live IBKR quote and generate three Python-sized draft plans.",
    keywords: ["screenshot", "image", "fresh", "stale", "mismatch", "thesis", "drafts", "intraday", "swing", "options"],
    steps: [
      "Open the Agent dock's Thesis panel, enter a ticker, risk budget, and horizon, and attach a chart PNG or JPEG (under 3 MB).",
      "The model transcribes only ticker, timeframe, timestamp, and price; Python verifies the timestamp is within one bar and the price matches a fresh live IBKR bid/ask.",
      "Build the Intraday, Swing, and Options alternatives (unavailable data is labeled truthfully, never fabricated) and explicitly click Save drafts to add them to Plans.",
    ],
    callouts: [
      {
        tone: "safety",
        label: "Screenshots never set order prices",
        body: "Draft prices and sizes always come from IBKR market data and PlanEngine. Saving drafts writes local plans only and sends zero broker orders.",
      },
    ],
    openIn: { label: "Open Ideas", to: "/ideas" },
  },
  {
    id: "live-checkins-and-boundaries",
    section: "agent",
    title: "Live check-ins and strict Agent boundaries",
    summary: "Orbit surfaces local event cards during live trades, while keeping the Agent completely locked out of order controls and credentials.",
    keywords: ["check-ins", "refusal", "blocked", "mcp", "security", "boundary", "orders", "safety"],
    steps: [
      "During an open trade, local check-in cards appear in Live for fills, targets, near-stop quotes, volume spikes, and intraday checkpoints.",
      "You can optionally ask the Agent to explain a check-in, or act directly in Live. Expiring check-ins never trigger broker actions.",
    ],
    callouts: [
      {
        tone: "safety",
        label: "The Agent can never trade",
        body: "Order controls carry data-agent-hidden, credentials carry data-agent-secret, the separate MCP listener exposes only read-only market_quote, and requests asking the Agent to place, modify, or cancel orders are refused.",
      },
    ],
    openIn: { label: "Open Live", to: "/live" },
  },
];
