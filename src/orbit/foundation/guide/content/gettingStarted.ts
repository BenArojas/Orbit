import type { GuideTopic } from "@/types/guide";

export const GETTING_STARTED_TOPICS: readonly GuideTopic[] = [
  {
    id: "workflow-overview",
    section: "start",
    visual: "workflow-loop",
    title: "The Orbit workflow: Ideas → Plans → Live → Review",
    summary: "Orbit keeps research, risk-sized planning, trade management, and journaling in one deterministic desktop loop.",
    keywords: ["workflow", "overview", "start", "paper", "sidecar", "math", "python", "onboarding", "guided", "demo"],
    steps: [
      "Use Get started on Ideas to connect an Agent provider (or try the interactive demo), check your IBKR Paper connection, and walk through your first paper plan step by step.",
      "Start in Ideas to check market stance, inspect Matching tickers side by side, consult the Agent on scan evidence, compare relative strength, inspect charts, and set alerts.",
      "Move to Plans (or draft right beside the chart) to size shares or single-leg options to your exact dollar risk budget, with guided drafts locked to Paper-only accounts.",
      "Use Live after arming or filling a plan to manage stops, partial fills, target forks, and non-Orbit IBKR holdings across Positions, Exposure, and P&L drivers.",
      "Finish in Review to inspect closed trade stories, playbook R-multiples, and what the Agent sees in memory.",
    ],
    callouts: [
      {
        tone: "safety",
        label: "Python owns every actionable number",
        body: "Position size, planned risk, indicators, playbooks, Compare metrics, and guardrails are computed in the local Python sidecar, never guessed by the UI or Agent.",
      },
      {
        tone: "safety",
        label: "Strict port and account-prefix match",
        body: "Paper ports (4002/7497) require a single DU account, and live ports (4001/7496) require a single U account. Paper and live plans stay isolated by account binding.",
      },
    ],
    openIn: { label: "Start the guided setup", to: "/ideas?gettingStarted=1" },
  },
  {
    id: "paper-broker-connection",
    section: "start",
    title: "Connect IB Gateway or TWS (Paper or Live)",
    summary: "Connect once in Settings to stream live quotes, candles, option chains, and order state on your paper or live account.",
    keywords: ["ibkr", "gateway", "tws", "connect", "port", "4002", "7497", "4001", "7496", "live", "10197", "disconnect"],
    steps: [
      "Open IB Gateway (paper 4002 / live 4001) or TWS (paper 7497 / live 7496) on this Mac.",
      "Go to Settings → Broker connection, select your app and mode, and click Connect.",
      "Verify the top bar shows Paper workspace or Live account before arming orders.",
    ],
    callouts: [
      {
        tone: "tip",
        label: "No live quotes? Check competing sessions",
        body: "IBKR blocks paper live quotes (Error 10197 / 162) if IBKR Mobile or another live session is logged in on the same account. Log out on your phone to restore live data.",
      },
      {
        tone: "safety",
        label: "Fail-closed when disconnected",
        body: "When Gateway disconnects, placing locks immediately while resting stops and targets already at IBKR keep working. Saved watchlists, Leaders, and Review stay readable offline.",
      },
    ],
    openIn: { label: "Broker settings", to: "/settings#paper-broker" },
  },
  {
    id: "navigation-themes-shortcuts",
    section: "start",
    title: "Command Palette, themes, and navigation",
    summary: "Move across workspaces quickly with keyboard shortcuts and switch between Concrete light and Warm Graphite dark.",
    keywords: ["command", "palette", "search", "theme", "light", "dark", "concrete", "graphite", "shortcuts"],
    steps: [
      "Press Cmd+K (Ctrl+K) from any screen to jump between workspaces, open this Guide, or toggle theme.",
      "Press Cmd+Shift+D (Ctrl+Shift+D) to flip between Concrete (light) and Warm Graphite (dark).",
      "Press ? outside any text field to open this Guide pre-filtered to your current screen.",
      "Toggle Pro details in Settings to display extra technical metadata such as Leaders publication revisions.",
    ],
    shortcuts: [
      { keys: ["⌘K"], action: "Open Command Palette", scope: "Global" },
      { keys: ["⌘⇧D"], action: "Toggle Concrete / Warm Graphite theme", scope: "Global" },
      { keys: ["?"], action: "Open Feature Guide for current screen", scope: "Global" },
    ],
    openIn: { label: "Open Settings", to: "/settings" },
  },
];
