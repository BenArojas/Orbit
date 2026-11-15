import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { sidecarRequest } from "@/lib/sidecarClient";
import { moonmarketApi } from "@/modules/moonmarket/api";
import { planError } from "./api";

export function OptionPicker({ select, invalidate }: { select: (conid: number) => void; invalidate: () => void }) {
  const [ticker, setTicker] = useState("");
  const [lookup, setLookup] = useState("");
  const [expiration, setExpiration] = useState("");
  const [strike, setStrike] = useState("");
  const [right, setRight] = useState<"call" | "put">("call");
  const underlying = useQuery({ queryKey: ["option-underlying", lookup],
    queryFn: ({ signal }) => sidecarRequest<{ conid: number }>("GET", `/market/conid/${encodeURIComponent(lookup)}?sec_type=STK`, undefined, signal),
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
  return <div className="plan-console option-picker">
    <h3>Choose a long single-leg option</h3>
    <div className="plan-fields">
      <label>Underlying ticker<input aria-label="Option underlying ticker" value={ticker} onChange={(event) => {
        setTicker(event.target.value); setLookup(""); setExpiration(""); setStrike(""); invalidate();
      }} /></label>
      <Button disabled={!ticker.trim() || underlying.isFetching} onClick={() => {
        setLookup(ticker.trim().toUpperCase()); setExpiration(""); setStrike(""); invalidate();
      }}>Load option expirations</Button>
      <label>Expiry<select aria-label="Option expiry" value={expiration} disabled={!expirations.isSuccess || expirations.isFetching}
        onChange={(event) => { setExpiration(event.target.value); setStrike(""); invalidate(); }}>
        <option value="">Choose expiry</option>{expirations.data?.expirations.map((value) => <option key={value}>{value}</option>)}
      </select></label>
      <label>Strike<select aria-label="Option strike" value={strike} disabled={!chain.isSuccess || chain.isFetching}
        onChange={(event) => { setStrike(event.target.value); invalidate(); }}>
        <option value="">Choose strike</option>{chain.data?.all_strikes.map((value) => <option key={value}>{value}</option>)}
      </select></label>
      <label>Right<select aria-label="Option right" value={right} onChange={(event) => { setRight(event.target.value as "call" | "put"); invalidate(); }}>
        <option value="call">Long call</option><option value="put">Long put</option>
      </select></label>
    </div>
    {error && <p role="alert">{planError(error)}</p>}
    {[underlying, expirations, chain, contract].some((query) => query.isFetching) && <p>Loading broker contract data. No order is sent.</p>}
    {picked && <><p>{picked.symbol} · {picked.expiration} · strike {picked.strike} · {picked.right} · contract {picked.contractId}</p>
      <Button onClick={() => select(picked.contractId)}>Use this {right}</Button></>}
    {!!strike && contract.isSuccess && !contract.isFetching && !picked && <p>This side is unavailable for the selected contract.</p>}
    {cid && expirations.isSuccess && !expirations.data.expirations.length && <p>No option expirations available.</p>}
    <p>Contract selection only. Enter your premium limit below. No automatic stop, target, or bracket; exits are manual. Missing quote/Greeks do not become estimates.</p>
  </div>;
}
