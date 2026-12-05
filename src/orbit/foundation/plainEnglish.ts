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
  | "net_liq";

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
};

export function formatPlainTerm(key: TermKey, showPro: boolean): string {
  const term = PLAIN_TERMS[key];
  return showPro ? `${term.plain} (${term.pro})` : term.plain;
}
