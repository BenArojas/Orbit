export type OptionContract = {
  contractId: number; underlyingConid: number; expiration: string; strike: number;
  right: "C" | "P"; type: "call" | "put"; symbol: string;
  lastPrice: number | null; bid: number | null; ask: number | null;
  volume: number | null; delta: number | null; bidSize: number | null; askSize: number | null;
  greeks: Record<string, number | null> | null; greeks_status: string; market_data_type: string; freshness: string;
};
export type OptionExpirations = { underlying_conid: number; symbol: string; expirations: string[] };
export type OptionChain = { underlying_conid: number; expiration: string; all_strikes: number[] };
export type OptionPair = { strike: number; data: Partial<Record<"call" | "put", OptionContract>> };
