import { useEffect, useState } from "react";
import { Button } from "@ui-sdk/react/button";
import { Picker } from "../components/Picker";
import { MiniOptionChain } from "./MiniOptionChain";
import { useOptionPicker } from "./useOptionPicker";
import { planError } from "./api";

const optionTypes = [{ items: [{ value: "call", label: "Call" }, { value: "put", label: "Put" }] }] as const;

function optionDate(value: string) {
  return /^\d{8}$/.test(value) ? `${value.slice(0, 4)}-${value.slice(4, 6)}-${value.slice(6)}` : value;
}

function OptionPickerStatus({ state, pending }: { state: ReturnType<typeof useOptionPicker>; pending: boolean }) {
  const { picked, error, strike, right, expirations } = state;
  return <>
    {picked && <div className="option-summary" role="status"><strong>{picked.symbol} · {optionDate(picked.expiration)} · ${picked.strike} {right}</strong>
      <span>Verified contract · 100-share multiplier</span></div>}
    {pending && <p role="status">Finding contract…</p>}
    {error && <p role="alert">{planError(error)}</p>}
    {!pending && !error && strike && !picked && <p>This contract is unavailable.</p>}
    {expirations.isSuccess && !expirations.data.expirations.length && <p>No option expiries available.</p>}
  </>;
}

function OptionContractFields({ state, invalidate }: { state: ReturnType<typeof useOptionPicker>; invalidate: () => void }) {
  const { expiration, setExpiration, strike, setStrike, right, setRight, expirations, chain } = state;
  return <div className="option-contract-fields">
    <Picker label="Expiry" accessibleLabel="Option expiry" value={expiration} disabled={!expirations.isSuccess || expirations.isFetching}
      groups={[{ items: [{ value: "", label: "Choose expiry" }, ...(expirations.data?.expirations ?? []).map((v) => ({ value: v, label: optionDate(v) }))] }]}
      onChange={(v) => { setExpiration(v); setStrike(""); invalidate(); }} />
    <Picker label="Type" accessibleLabel="Option right" value={right} groups={optionTypes}
      onChange={(v) => { if (v !== right) { setRight(v); invalidate(); } }} />
    <Picker label="Strike" accessibleLabel="Option strike" value={strike} disabled={!chain.isSuccess || chain.isFetching}
      groups={[{ items: [{ value: "", label: "Choose strike" }, ...(chain.data?.all_strikes ?? []).map((v) => ({ value: String(v), label: `$${v}` }))] }]}
      onChange={(v) => { setStrike(v); invalidate(); }} />
  </div>;
}

export function OptionPicker({ select, invalidate }: { select: (conid: number) => void; invalidate: () => void }) {
  const [showMiniChain, setShowMiniChain] = useState(false);
  const state = useOptionPicker();
  const { ticker, setTicker, lookup, setLookup, expiration, setExpiration, setStrike, setRight,
    underlying, cid, expirations, chain, contract, picked } = state;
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
    <div className="option-underlying"><label>Underlying ticker<input aria-label="Option underlying ticker" value={ticker} onChange={(e) => {
      setTicker(e.target.value); setLookup(""); setExpiration(""); setStrike(""); invalidate();
    }} onKeyDown={(e) => { if (e.key === "Enter" && !e.nativeEvent.isComposing) { e.preventDefault(); load(); } }} /></label>
      <Button type="button" disabled={!ticker.trim() || underlying.isFetching || expirations.isFetching} onClick={load}>Find expiries</Button></div>
    <OptionContractFields state={state} invalidate={invalidate} />
    {cid && expiration && <div className="plan-actions">
      <Button type="button" onClick={() => setShowMiniChain((v) => !v)}>{showMiniChain ? "Hide ATM mini-chain" : "Show ±5 ATM mini-chain"}</Button>
    </div>}
    {showMiniChain && <MiniOptionChain underlyingConid={cid} expiration={expiration} onSelectLeg={(leg, pickedStrike) => {
      setRight(leg.right === "C" ? "call" : "put"); setStrike(String(pickedStrike)); select(leg.conid);
    }} />}
    <OptionPickerStatus state={state} pending={pending} />
  </div>;
}
