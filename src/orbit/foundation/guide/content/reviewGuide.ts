import type { GuideTopic } from "@/types/guide";

export const REVIEW_TOPICS: readonly GuideTopic[] = [
  {
    id: "trade-stories-and-playbooks",
    section: "review",
    visual: "review-memory",
    title: "Durable trade stories and Playbook results",
    summary: "Every closed Orbit trade is reconstructed from SQLite plan, order, execution, and commission records with exact net P&L and R.",
    keywords: ["review", "journal", "stories", "playbook", "win rate", "average r", "commissions", "pnl"],
    steps: [
      "Open Review after closing trades to read each trade's chronological story (entry, stop adjustments, target choices, and exit).",
      "Inspect Playbook results to compare trade count, win rate, and average realized R by setup style.",
      "Restart or reconnect anytime: executions are deduplicated by IBKR execution ID and commissions are counted exactly once.",
    ],
    openIn: { label: "Open Review", to: "/review" },
  },
  {
    id: "unmatched-activity-and-memory",
    section: "review",
    title: "Unmatched broker activity and Agent memory preview",
    summary: "External fills stay isolated from Orbit trades, and Review shows the exact Level 0 or Level 1 payload sent to the Agent.",
    keywords: ["unmatched", "offline", "reconciliation", "memory", "level 0", "level 1", "privacy", "payload"],
    steps: [
      "Check Unmatched broker activity for fills or position shifts made outside Orbit; Orbit never silently attaches them to a plan.",
      "Scroll to Agent memory to inspect the exact summary table sent when Level 1 memory is active (or confirm nothing is sent at Level 0).",
    ],
    openIn: { label: "Open Review", to: "/review" },
  },
];
