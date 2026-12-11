import type { GuideTopic } from "@/types/guide";

export const IDEAS_TOPICS: readonly GuideTopic[] = [
  {
    id: "market-strip-setups-playbooks",
    section: "ideas",
    visual: "ideas-pipeline",
    title: "Market Strip, Setups, and Playbook tuning",
    summary: "Check market posture first, then review stocks matching today's active playbooks with transparent rule pass/fail evidence.",
    keywords: ["market", "posture", "healthy", "selective", "defensive", "setups", "matching tickers", "playbooks", "spy", "qqq", "iwm", "breadth", "pre-market", "after-hours", "ask agent"],
    steps: [
      "Read Market overview at the top of Ideas for SPY, QQQ, and IWM live regular-session prices (plus Pre-market or After-hours prices right below the close outside regular hours) alongside completed-session market stance and sector breadth.",
      "Use Matching tickers to see Candidates, Checked, Need more data, and Not scanned counts, then filter by Matches, 1 rule away, or All scanned.",
      "Select any ticker in the fixed left list to inspect its price history coverage, switch playbooks, review the Observed / Required / Result rule table, or click Ask Agent to open the Agent dock preloaded with that ticker's exact scan evidence.",
      "Open Playbooks to adjust rule thresholds (such as RS minimum or which postures enable a playbook) and re-evaluate today's candidates.",
    ],
    callouts: [
      {
        tone: "limit",
        label: "Honest data coverage",
        body: "Tickers without usable price history do not count as checked. If the broker is disconnected, Setups shows Scan paused along with the last checked results.",
      },
    ],
    openIn: { label: "Open Ideas", to: "/ideas" },
  },
  {
    id: "leaders-and-watchlists",
    section: "ideas",
    title: "Leaders and local watchlists",
    summary: "Combine published relative-strength rankings with your own Orbit-local watchlists that persist offline.",
    keywords: ["leaders", "rs", "relative strength", "fred", "refresh", "watchlist", "import", "paste", "tickers", "offline"],
    steps: [
      "Use Leaders to scan compact ticker, company, and published RS rows; the publication date, staleness notice, and Last checked timestamp appear at the top.",
      "Orbit checks for a newer Fred6725 publication automatically when Ideas opens while IBKR is connected, or click Check for new list in the Leaders header anytime.",
      "Create local watchlists or paste comma/newline ticker lists to resolve verified US stock conids via IBKR.",
      "Use the chart header's watchlist control to add or remove the current stock from any local list.",
    ],
    callouts: [
      {
        tone: "limit",
        label: "Published RS coverage",
        body: "The published Leaders feed is a top-30 snapshot, not a full-market universe rank. An omitted ticker is never labeled as lagging.",
      },
    ],
    openIn: { label: "Open Ideas", to: "/ideas" },
  },
  {
    id: "charts-timeframes-live-candles",
    section: "ideas",
    title: "Charts, timeframes, live candles, and drawings",
    summary: "Analyze 1min through monthly charts with live regular-session candle updates, completed-bar moving averages, and saved levels.",
    keywords: ["chart", "candles", "stream", "timeframe", "1min", "5min", "15min", "1h", "4h", "daily", "weekly", "monthly", "ema", "sma", "drawings", "levels"],
    steps: [
      "Pick any timeframe from 1min, 5min, 15min, 30min, 1h, 4h, 1d, 1w, or 1m (monthly) in the Chart Toolbar; charts keep their height with a quiet grid while loading and stay mounted across refreshes.",
      "During regular hours, 1min through 1d charts stream live forming TRADES candles and automatically refresh completed-bar indicators on bar rollover.",
      "Draw horizontal levels or trendlines and save them locally per instrument; scroll to zoom and drag to pan. If a plot error occurs, click Retry chart inside the plot without losing the symbol or timeframe controls.",
      "Use the chart bell control to set a local price alert directly at a level.",
    ],
    callouts: [
      {
        tone: "tip",
        label: "Warm-up transparency",
        body: "9/21 EMA and 50/200 SMA only render once enough completed bars exist. Short histories display how many bars are missing instead of plotting a misleading line.",
      },
    ],
    openIn: { label: "Open Ideas", to: "/ideas" },
  },
  {
    id: "compare-and-intraday-rs",
    section: "ideas",
    visual: "compare-rs",
    title: "Compare and intraday relative strength",
    summary: "Measure whether a stock is leading or lagging SPY, its sector ETF, and peers across historical periods and intraday sessions.",
    keywords: ["compare", "divergence", "rs line", "sector", "smh", "peers", "intraday", "benchmark", "leading", "lagging"],
    steps: [
      "Select a stock in Ideas and open Compare to align normalized 1M, 3M, 6M, and 1Y returns against SPY, its mapped sector ETF, and up to three peers.",
      "Check the verdict (Leading, Lagging, or In line within 2 points) and RS-line new-high flags.",
      "Switch to the intraday strength view during the session to track live relative strength against the benchmark.",
    ],
    callouts: [
      {
        tone: "limit",
        label: "No fabricated sector proxies",
        body: "If a symbol has no verified sector mapping or missing history, Compare marks sector data unavailable instead of substituting SPY.",
      },
    ],
    openIn: { label: "Open Ideas", to: "/ideas" },
  },
  {
    id: "price-alerts",
    section: "ideas",
    title: "Price alerts",
    summary: "Set durable local price rules evaluated on TWS bars so you know when a level breaks without watching every tick.",
    keywords: ["alerts", "triggers", "bell", "scanner", "dismiss", "snooze", "rules"],
    steps: [
      "Add an alert from the chart's price-alert button or the Alerts panel in Ideas.",
      "Edit, dismiss, or snooze fired alerts; dismissals persist across restarts and stay quiet until a fresh clear → match transition occurs.",
    ],
    openIn: { label: "Open Ideas", to: "/ideas" },
  },
];
