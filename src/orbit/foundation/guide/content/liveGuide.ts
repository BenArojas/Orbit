import type { GuideTopic } from "@/types/guide";

export const LIVE_TOPICS: readonly GuideTopic[] = [
  {
    id: "stop-rail-and-one-click-protection",
    section: "live",
    visual: "stop-rail",
    title: "Stop rail, one-click protection, and widening with a reason",
    summary: "Tightening risk takes one click or shortcut; widening risk requires a typed reason, per-trade limit check, and 400 ms hold.",
    keywords: ["live", "stop", "rail", "tighten", "widen", "stop to entry", "breakeven", "exit", "shortcut"],
    steps: [
      "Drag the stop up on the Stop Rail or press T to tighten immediately; press L to move your stop to entry once price is above average entry.",
      "Drag the stop down or press W to open the inline Widen panel, enter a short reason (at least 8 characters), verify the new risk fits your max-risk guardrail, and hold for 400 ms.",
      "Press Shift+E to market-exit the active Orbit trade (exits and tightening remain available even while new risk is locked).",
    ],
    callouts: [
      {
        tone: "safety",
        label: "Parent-linked stop safety",
        body: "Orbit modifies only proven parent-linked protective stops and snaps prices to the contract's minimum tick. Unsupported standalone explicit-OCA modifications stay disabled (IBKR error 10326).",
      },
    ],
    shortcuts: [
      { keys: ["T"], action: "Tighten stop on active Orbit trade", scope: "Live" },
      { keys: ["L"], action: "Move stop to entry (breakeven)", scope: "Live" },
      { keys: ["W"], action: "Open inline Widen stop check", scope: "Live" },
      { keys: ["⇧E"], action: "Exit active Orbit trade at market", scope: "Live" },
    ],
    openIn: { label: "Open Live", to: "/live" },
  },
  {
    id: "target-fork-and-partial-fills",
    section: "live",
    visual: "live-fork-flatten",
    title: "Target 1 fork and partial-fill handling",
    summary: "React to Target 1 fills with clear one-click choices and cancel unfilled entry remainders while verifying surviving stop coverage.",
    keywords: ["target", "fork", "partial", "fill", "cancel remainder", "protection warning", "1", "2", "3", "45s"],
    steps: [
      "When Target 1 fills on a multi-target trade, choose Keep plan (1), Lock in profit / stop to entry (2), or Exit now (3). If you do not choose within 45 seconds, Orbit keeps the existing plan without extra broker actions.",
      "If an entry fills partially, check the actual open risk on the Partial Fill banner and click Cancel the rest (or keep waiting).",
      "After canceling an unfilled remainder, Orbit refreshes open orders and displays an explicit protection warning if surviving stop shares do not match your open shares.",
    ],
    shortcuts: [
      { keys: ["1", "2", "3"], action: "Choose Target 1 fork action (Keep / Lock / Exit)", scope: "Live (Target fork)" },
      { keys: ["C"], action: "Cancel unfilled entry remainder", scope: "Live (Partial fill)" },
    ],
    openIn: { label: "Open Live", to: "/live" },
  },
  {
    id: "holdings-catchup-and-flatten",
    section: "live",
    title: "Holdings, While you were away catch-up, and Orbit-only Flatten",
    summary: "See non-Orbit holdings alongside Orbit trades, review missed fills after reconnect, and flatten only Orbit-managed positions.",
    keywords: ["holdings", "positions", "exposure", "pnl drivers", "short", "long", "protect", "flatten", "orbit only", "catch up", "away", "unmatched", "working orders"],
    steps: [
      "Click While you were away to inspect events that occurred while disconnected and any unmatched broker fills or position changes.",
      "Review non-Orbit holdings across three consistent views: Positions (Long/Short side badges, 3M vs SPY, and Protect it controls), Exposure (signed market value, long/short totals, and each position's share of gross exposure including shorts), and P&L drivers (Today and Unrealized contributors and detractors).",
      "Account-wide totals stay labeled separately from non-Orbit holdings totals so unmanaged and Orbit-managed positions are never mixed.",
      "Press Shift+F or click Flatten Orbit trades to close active Orbit trades and cancel Orbit-armed entries only.",
    ],
    callouts: [
      {
        tone: "safety",
        label: "Flatten never liquidates unmanaged holdings",
        body: "Flatten Orbit trades strictly targets Orbit-managed positions and Orbit-armed entry orders. Other IBKR holdings and manual orders remain untouched and must be managed individually.",
      },
    ],
    shortcuts: [
      { keys: ["⇧F"], action: "Flatten Orbit-managed trades and armed entries only", scope: "Live" },
    ],
    openIn: { label: "Open Live", to: "/live" },
  },
];
