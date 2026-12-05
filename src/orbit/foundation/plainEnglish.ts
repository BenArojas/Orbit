export type TermKey =
  | "atr"
  | "rvol"
  | "dte"
  | "delta"
  | "beta"
  | "vwap"
  | "pdh"
  | "pdl"
  | "pdc"
  | "pmh"
  | "pml"
  | "r_multiple"
  | "net_liq"
  | "entry_slippage"
  | "mae"
  | "mfe"
  | "profit_factor"
  | "expectancy"
  | "max_drawdown";

export interface PlainTerm {
  plain: string;
  pro: string;
  explanation: string;
}

export const PLAIN_TERMS: Record<TermKey, PlainTerm> = {
  atr: {
    plain: "Normal daily swing",
    pro: "ATR (14)",
    explanation: "How much this stock typically moves in a single day, averaged over the past 14 trading days.",
  },
  rvol: {
    plain: "Volume vs. normal",
    pro: "RVOL",
    explanation: "Today's trading volume compared to the usual volume at this exact time of day (1.0x = normal).",
  },
  dte: {
    plain: "Days left",
    pro: "DTE",
    explanation: "Calendar days remaining until the option contract expires.",
  },
  delta: {
    plain: "Move per $1",
    pro: "Delta",
    explanation: "Estimated dollar change in option price when the stock moves by $1.",
  },
  beta: {
    plain: "Move per 1% market move",
    pro: "Beta",
    explanation: "How strongly this stock tends to move when the overall market moves 1%.",
  },
  vwap: {
    plain: "Session avg price",
    pro: "VWAP",
    explanation: "Volume-weighted average price paid by traders so far in today's regular session.",
  },
  pdh: {
    plain: "Prior Day High",
    pro: "PDH",
    explanation: "Highest price traded during the previous completed market session.",
  },
  pdl: {
    plain: "Prior Day Low",
    pro: "PDL",
    explanation: "Lowest price traded during the previous completed market session.",
  },
  pdc: {
    plain: "Prior Day Close",
    pro: "PDC",
    explanation: "Closing price from the previous completed market session.",
  },
  pmh: {
    plain: "Premarket High",
    pro: "PMH",
    explanation: "Highest price traded before the 9:30 AM ET regular market open.",
  },
  pml: {
    plain: "Premarket Low",
    pro: "PML",
    explanation: "Lowest price traded before the 9:30 AM ET regular market open.",
  },
  r_multiple: {
    plain: "Risk units (R)",
    pro: "R-Multiple",
    explanation: "Profit or loss measured as a multiple of your planned risk budget (1R = 100% of planned risk).",
  },
  net_liq: {
    plain: "Total account value",
    pro: "Net Liquidation",
    explanation: "Total value of cash and open positions in your account right now.",
  },
  entry_slippage: {
    plain: "Fill vs. plan",
    pro: "Entry Slippage",
    explanation: "Difference between your actual fill price and planned entry. Positive means worse than planned; negative means price improvement.",
  },
  mae: {
    plain: "Worst dip",
    pro: "MAE (Max Adverse Excursion)",
    explanation: "Deepest unrealized drawdown observed in cached bars between entry and exit.",
  },
  mfe: {
    plain: "Best peak",
    pro: "MFE (Max Favorable Excursion)",
    explanation: "Highest unrealized profit observed in cached bars between entry and exit.",
  },
  profit_factor: {
    plain: "Win-to-loss dollars",
    pro: "Profit Factor",
    explanation: "Total dollars made on winning trades divided by total dollars lost on losing trades. Above 1.0 is profitable.",
  },
  expectancy: {
    plain: "Avg per trade",
    pro: "Expectancy",
    explanation: "Average realized profit or loss per closed trade, in dollars and risk units (R).",
  },
  max_drawdown: {
    plain: "Deepest pullback",
    pro: "Max Drawdown",
    explanation: "Largest peak-to-trough drop in cumulative closed-trade results.",
  },
};

export function formatPlainTerm(key: TermKey, showPro: boolean): string {
  const term = PLAIN_TERMS[key];
  return showPro ? `${term.plain} (${term.pro})` : term.plain;
}
