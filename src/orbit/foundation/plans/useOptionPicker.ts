import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { moonmarketApi } from "@/modules/moonmarket/api";
import { plansApi } from "./api";

export function useOptionPicker() {
  const [ticker, setTicker] = useState("");
  const [lookup, setLookup] = useState("");
  const [expiration, setExpiration] = useState("");
  const [strike, setStrike] = useState("");
  const [right, setRight] = useState<"call" | "put">("call");
  const underlying = useQuery({ queryKey: ["option-underlying", lookup],
    queryFn: ({ signal }) => plansApi.stockConid(lookup, signal),
    enabled: !!lookup, retry: false });
  const cid = underlying.isError ? undefined : underlying.data?.conid;
  const expirations = useQuery({ queryKey: ["option-expirations", cid],
    queryFn: ({ signal }) => moonmarketApi.moonmarketOptionExpirations(cid!, lookup, signal),
    enabled: !!cid, retry: false });
  const chain = useQuery({ queryKey: ["option-strikes", cid, expiration],
    queryFn: ({ signal }) => moonmarketApi.moonmarketOptionChain(cid!, expiration, signal),
    enabled: !!cid && !!expiration, retry: false });
  const contract = useQuery({ queryKey: ["option-contract", cid, expiration, strike],
    queryFn: ({ signal }) => moonmarketApi.moonmarketOptionContract(cid!, expiration, Number(strike), signal),
    enabled: !!cid && !!expiration && !!strike, retry: false });
  const picked = contract.isSuccess && !contract.isFetching ? contract.data.data[right] : undefined;
  const error = underlying.error || expirations.error || chain.error || contract.error;
  return { ticker, setTicker, lookup, setLookup, expiration, setExpiration, strike, setStrike, right, setRight, underlying, cid, expirations, chain, contract, picked, error };
}
