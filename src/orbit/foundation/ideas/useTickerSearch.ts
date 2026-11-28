import { useMutation } from "@tanstack/react-query";
import { parallaxApi } from "@/modules/parallax/api";
import type { Candidate } from "./api";

export function useTickerSearch() {
  return useMutation({
    mutationFn: async (symbol: string): Promise<Candidate> => {
      const result = await parallaxApi.resolveConid(symbol, "STK");
      if (!result.conid) throw new Error("Ticker not found. Check the symbol and try again.");
      return { conid: result.conid, symbol: result.symbol ?? symbol, name: result.companyName ?? null, lists: [], leader: false };
    },
  });
}
