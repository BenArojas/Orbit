import type { GuideTopic } from "@/types/guide";

export const PLANS_TOPICS: readonly GuideTopic[] = [
  {
    id: "chart-side-drafting",
    section: "plans",
    title: "Chart-side stock plan drafting",
    summary: "Sketch trigger, limit, stop, targets, and risk budget directly beside the chart, then promote verified drafts into Plans.",
    keywords: ["chart", "draft", "discard", "remove", "paper-only", "plan", "sizing", "entry", "stop", "target", "promote", "revision"],
    steps: [
      "Open the plan workspace beside the Ideas chart to enter trigger, limit entry, protective stop, targets, and dollar risk budget.",
      "Inline share count updates using the engine's exact Decimal sizing math before anything is saved as a plan.",
      "Save the draft locally (even while disconnected), reopen it anytime from Plans → Working drafts, or click Discard draft (with ticker confirmation) to remove an unneeded saved draft.",
      "Promote a draft once verified broker metadata is available to create an immutable Plan revision. Drafts created from the first-run guide carry a Paper-only restriction checked before sending.",
    ],
    callouts: [
      {
        tone: "safety",
        label: "Drafting never sends orders",
        body: "Chart drafts live in SQLite outside the broker order path. Promoting a draft creates a saved plan revision with zero broker calls.",
      },
    ],
    openIn: { label: "Open Plans", to: "/plans" },
  },
  {
    id: "risk-sizing-and-revisions",
    section: "plans",
    visual: "stock-sizing",
    title: "Risk-based sizing and immutable revisions",
    summary: "Size stock trades by worst-allowed entry minus stop, and lock every accepted edit to a numbered revision.",
    keywords: ["risk", "slider", "shares", "sizing", "revision", "diff", "breakout", "intraday", "swing"],
    steps: [
      "Adjust the shared risk budget slider to resize Intraday, Swing, and Options alternatives simultaneously.",
      "Review the exact share calculation: floor(risk_budget / (entry_limit - stop)).",
      "Accept any edit to mint a new immutable revision. Submitting always checks the exact revision ID so stale edits can never be sent.",
    ],
    callouts: [
      {
        tone: "limit",
        label: "Planned risk is an estimate",
        body: "Stops can gap and slippage or commissions can increase realized loss. Orbit never labels planned price-to-stop risk as a guaranteed maximum loss.",
      },
    ],
    openIn: { label: "Open Plans", to: "/plans" },
  },
  {
    id: "watch-price-stream",
    section: "plans",
    visual: "watch-proximity",
    title: "Watch Price live stream",
    summary: "Track how close watched plans are to entry in real time without sending any orders.",
    keywords: ["watch", "watch price", "stream", "waiting", "near", "at entry", "past limit", "chase"],
    steps: [
      "Mark any saved plan to Watch so it appears in your Watch Price panel.",
      "Orbit streams live IBKR ticks directly to Watch Price (waiting, near, at_entry, or past_limit) instead of polling.",
      "Use the manual Refresh button anytime for an on-demand check; stale or disconnected feeds clear old prices rather than showing stale quotes as live.",
    ],
    openIn: { label: "Open Plans", to: "/plans" },
  },
  {
    id: "single-leg-options-picker",
    section: "plans",
    title: "Long single-leg Options picker",
    summary: "Select exact USD 100-share call or put contracts sized strictly by full premium risk.",
    keywords: ["options", "call", "put", "expiry", "strike", "mini-chain", "copilot", "greeks", "premium", "single-leg", "manual exit", "ask agent"],
    steps: [
      "Choose an underlying stock, expiration date, strike, and Call or Put in Plan an option, or open the ±5 ATM mini-chain to compare listed strikes and click any quoted leg (or Use mid / Use ask) to populate your limit premium.",
      "Enter your limit premium and risk budget; Python calculates contracts = floor(risk_budget / (premium * 100)), shows Planned risk, Cost per contract, and Budget left, and returns 0 if one contract exceeds your budget.",
      "Set an optional entry expiry (No expiry, Today 4:00 PM ET, or Custom) or click Ask Agent to review liquidity, breakeven, and theta risk with full contract context.",
      "Or launch Options Copilot (Guided) to compare up to three capped-risk structures (Steady debit spread, Balanced, and High-Leverage); unquoted legs never fabricate profit estimates or allow staging.",
    ],
    callouts: [
      {
        tone: "limit",
        label: "Manual exits only for options in v1",
        body: "Orbit v1 allows long single-leg calls and puts only. No spreads, short options, or automatic option brackets/stops are sent. Any target shown is a reference alert only.",
      },
    ],
    openIn: { label: "Open Plans", to: "/plans" },
  },
  {
    id: "trusted-hold-and-guardrails",
    section: "plans",
    visual: "trusted-hold",
    title: "400 ms trusted hold and send-time guardrails",
    summary: "Risk-adding submissions require a deliberate 400 ms human hold and pass every fresh guardrail check at send time.",
    keywords: ["arm", "submit", "hold", "400ms", "guardrails", "spread", "chase", "daily loss", "cooldown", "rth", "buying power"],
    steps: [
      "Review preflight status (regular trading hours, fresh quote, spread, chase limit, buying power, daily realized loss, stop-out cooldown, and reconciled ledger).",
      "Press and hold the Arm button (mouse or Space/Enter) for 400 ms to submit the verified revision.",
      "Releasing early, blurring focus, or changing the plan or price immediately cancels the hold.",
      "Use one-click Cancel armed order to pull an unfilled entry back anytime, even while guardrails are locked.",
    ],
    callouts: [
      {
        tone: "safety",
        label: "Fail-closed guardrails",
        body: "Synthetic events, Agent actions, stale/unknown quotes, wide spreads, chasing past limit, unresolved same-day executions, or reaching your daily realized-loss limit all block new risk-adding orders.",
      },
    ],
    shortcuts: [
      { keys: ["Hold", "Space"], action: "Confirm 400 ms risk-adding hold (when focused)", scope: "Plans & Live" },
    ],
    openIn: { label: "Open Plans", to: "/plans" },
  },
];
