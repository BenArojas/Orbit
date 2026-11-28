import { useEffect } from "react";
import { Button } from "@ui-sdk/react/button";
import { Picker } from "../components/Picker";
import { useOptionPicker } from "./useOptionPicker";
import { planError } from "./api";

const optionTypes = [{ items: [{ value: "call", label: "Call" }, { value: "put", label: "Put" }] }] as const;

function optionDate(value: string) {
  return /^\d{8}$/.test(value) ? `${value.slice(0, 4)}-${value.slice(4, 6)}-${value.slice(6)}` : value;
}

export function OptionPicker({ select, invalidate }: { select: (conid: number) => void; invalidate: () => void }) {
  const { ticker, setTicker, lookup, setLookup, expiration, setExpiration, strike, setStrike, right, setRight,
    underlying, expirations, chain, contract, picked, error } = useOptionPicker();
  const match = picked?.contractId;
  useEffect(() => { if (match) select(match); }, [match, select]);
  const pending = [underlying, expirations, chain, contract].some((query) => query.isFetching);
  const load = () => {
    const symbol = ticker.trim().toUpperCase();
    if (!symbol) return;
    if (symbol === lookup) {
      if (underlying.isError) void underlying.refetch();
      else if (expirations.isError) void expirations.refetch();
      return;
    }
    setLookup(symbol); setExpiration(""); setStrike(""); invalidate();
  };
  return <div className="option-picker">
    <div className="option-underlying"><label>Underlying ticker<input aria-label="Option underlying ticker" value={ticker} onChange={(event) => {
      setTicker(event.target.value); setLookup(""); setExpiration(""); setStrike(""); invalidate();
    }} onKeyDown={(event) => {
      if (event.key === "Enter" && !event.nativeEvent.isComposing) { event.preventDefault(); load(); }
    }} /></label>
      <Button type="button" disabled={!ticker.trim() || underlying.isFetching || expirations.isFetching} onClick={load}>Find expiries</Button></div>
    <div className="option-contract-fields">
      <Picker label="Expiry" accessibleLabel="Option expiry" value={expiration} disabled={!expirations.isSuccess || expirations.isFetching}
        groups={[{ items: [{ value: "", label: "Choose expiry" }, ...(expirations.data?.expirations ?? []).map((value) => ({ value, label: optionDate(value) }))] }]}
        onChange={(value) => { setExpiration(value); setStrike(""); invalidate(); }} />
      <Picker label="Type" accessibleLabel="Option right" value={right} groups={optionTypes}
        onChange={(value) => { if (value !== right) { setRight(value); invalidate(); } }} />
      <Picker label="Strike" accessibleLabel="Option strike" value={strike} disabled={!chain.isSuccess || chain.isFetching}
        groups={[{ items: [{ value: "", label: "Choose strike" }, ...(chain.data?.all_strikes ?? []).map((value) => ({ value: String(value), label: `$${value}` }))] }]}
        onChange={(value) => { setStrike(value); invalidate(); }} />
    </div>
    {picked && <div className="option-summary" role="status"><strong>{picked.symbol} · {optionDate(picked.expiration)} · ${picked.strike} {right}</strong>
      <span>Verified contract · 100-share multiplier</span></div>}
    {pending && <p role="status">Finding contract…</p>}
    {error && <p role="alert">{planError(error)}</p>}
    {!pending && !error && strike && !picked && <p>This contract is unavailable.</p>}
    {expirations.isSuccess && !expirations.data.expirations.length && <p>No option expiries available.</p>}
  </div>;
}
