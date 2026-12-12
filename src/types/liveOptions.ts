export interface OptionQuote {
  price: string | null;
  method: "last" | "midpoint" | null;
  source: "live" | "delayed" | "frozen" | "delayed_frozen" | "unknown" | "partial" | "unavailable";
  received_at: string | null;
  age_seconds: number | null;
  greeks: Record<string, number | null> | null;
}

export interface OptionLeg {
  conid: number;
  side: "long" | "short";
  quantity: string | null;
  strike: string | null;
  right: string | null;
  expiry: string | null;
  quote: OptionQuote;
}

export interface OptionPosition {
  kind: "option" | "option_spread";
  symbol: string;
  state: "armed" | "open" | "closed" | "check_positions" | "disconnected_at_broker";
  quantity: string | null;
  entered: string;
  exited: string;
  entry_limit: string;
  entry_debit: string | null;
  entry_cost: string | null;
  open_pnl: string | null;
  realized_pnl: string | null;
  mark: string | null;
  multiplier: string | null;
  fees: string | null;
  expiry: string | null;
  days_to_expiry: number | null;
  underlying: { conid: number; symbol: string; asset_type: "stock" | "index" | null; quote: OptionQuote } | null;
  levels: { trigger_price: string; target_price: string; stop_price: string | null } | null;
  legs: OptionLeg[];
  quote_source: OptionQuote["source"];
  attention_reason: string | null;
}
