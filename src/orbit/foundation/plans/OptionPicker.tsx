import { useEffect, useState } from "react";
import { Button } from "@ui-sdk/react/button";
import type { OptionContract } from "@/types/optionPicker";
import { Picker } from "../components/Picker";
import { MiniOptionChain } from "./MiniOptionChain";
import { useOptionPicker } from "./useOptionPicker";
import { planError } from "./api";
import { formatOptionDate, legFillPrice, miniLegToContractPreview, optionMidPrice } from "./optionDisplay";

const optionTypes = [{ items: [{ value: "call", label: "Call" }, { value: "put", label: "Put" }] }] as const;

function SelectedContractCard({ picked, right, onFillPremium }: {
  picked: OptionContract; right: "call" | "put"; onFillPremium?: (price: string) => void;
}) {
  const mid = optionMidPrice(picked.bid, picked.ask);
  const hasBidAsk = picked.bid != null && picked.ask != null && picked.ask > 0;
  return <div className="option-quote-card" role="status">
    <div className="option-quote-top">
      <strong>{picked.symbol} · {formatOptionDate(picked.expiration)} · ${picked.strike} {right}</strong>
      <span className="option-verified-pill">Verified · 100×</span>
    </div>
    {hasBidAsk ? <div className="option-quote-metrics">
      <div className="option-quote-stats">
        <span>Bid <strong>${picked.bid!.toFixed(2)}</strong></span>
        <span className="option-quote-sep" aria-hidden="true">·</span>
        <span>Ask <strong>${picked.ask!.toFixed(2)}</strong></span>
        {mid != null && <><span className="option-quote-sep" aria-hidden="true">·</span><span>Mid <strong>${mid.toFixed(2)}</strong></span></>}
        {picked.delta != null && <><span className="option-quote-sep" aria-hidden="true">·</span><span>Δ <strong>{picked.delta.toFixed(2)}</strong></span></>}
        {picked.greeks?.impliedVol != null && <><span className="option-quote-sep" aria-hidden="true">·</span><span>IV <strong>{(picked.greeks.impliedVol * 100).toFixed(1)}%</strong></span></>}
      </div>
      {onFillPremium && <div className="option-quote-fill">
        {mid != null && <button type="button" onClick={() => onFillPremium(mid.toFixed(2))}>Use mid</button>}
        <button type="button" onClick={() => onFillPremium(picked.ask!.toFixed(2))}>Use ask</button>
      </div>}
    </div> : <p className="option-quote-note">
      {picked.lastPrice != null && picked.lastPrice > 0
        ? `Last traded $${picked.lastPrice.toFixed(2)} · Live bid/ask unavailable.`
        : "Live bid/ask unavailable · Enter your option premium limit on the right."}
    </p>}
  </div>;
}

function OptionPickerStatus({ state, preview, pending, onFillPremium }: {
  state: ReturnType<typeof useOptionPicker>; preview?: OptionContract; pending: boolean;
  onFillPremium?: (price: string, auto?: boolean) => void;
}) {
  const { picked, error, strike, right, expirations } = state;
  const shown = picked ?? preview;
  return <>
    {shown && <SelectedContractCard picked={shown} right={right} onFillPremium={onFillPremium ? (price) => onFillPremium(price, false) : undefined} />}
    {pending && !shown && <p className="option-status-note" role="status">Finding contract…</p>}
    {error && <p role="alert">{planError(error)}</p>}
    {!pending && !error && strike && !shown && <p className="option-status-note">This contract is unavailable.</p>}
    {expirations.isSuccess && !expirations.data.expirations.length && <p className="option-status-note">No option expiries available.</p>}
  </>;
}

function OptionContractFields({ state, invalidate }: { state: ReturnType<typeof useOptionPicker>; invalidate: () => void }) {
  const { expiration, setExpiration, strike, setStrike, right, setRight, expirations, chain } = state;
  return <div className="option-contract-fields">
    <Picker label="Expiry" accessibleLabel="Option expiry" value={expiration} disabled={!expirations.isSuccess || expirations.isFetching}
      groups={[{ items: [{ value: "", label: "Choose expiry" }, ...(expirations.data?.expirations ?? []).map((v) => ({ value: v, label: formatOptionDate(v) }))] }]}
      onChange={(v) => { setExpiration(v); setStrike(""); invalidate(); }} />
    <Picker label="Type" accessibleLabel="Option right" value={right} groups={optionTypes}
      onChange={(v) => { if (v !== right) { setRight(v); invalidate(); } }} />
    <Picker label="Strike" accessibleLabel="Option strike" value={strike} disabled={!chain.isSuccess || chain.isFetching}
      groups={[{ items: [{ value: "", label: "Choose strike" }, ...(chain.data?.all_strikes ?? []).map((v) => ({ value: String(v), label: `$${v}` }))] }]}
      onChange={(v) => { setStrike(v); invalidate(); }} />
  </div>;
}

export function OptionPicker({ selectedConid, select, invalidate, onFillPremium, onPickedChange }: {
  selectedConid?: number; select: (conid: number) => void; invalidate: () => void;
  onFillPremium?: (price: string, auto?: boolean) => void; onPickedChange?: (picked: OptionContract | undefined) => void;
}) {
  const [showMiniChain, setShowMiniChain] = useState(false);
  const [chainPreview, setChainPreview] = useState<OptionContract | undefined>(undefined);
  const state = useOptionPicker();
  const { ticker, setTicker, lookup, setLookup, expiration, setExpiration, setStrike, setRight,
    underlying, cid, expirations, chain, contract, picked } = state;
  const match = picked?.contractId;
  const activePreview = chainPreview && chainPreview.contractId === selectedConid ? chainPreview : undefined;
  useEffect(() => { if (match) select(match); }, [match, select]);
  useEffect(() => { onPickedChange?.(picked ?? activePreview); }, [picked, activePreview, onPickedChange]);
  const pending = [underlying, expirations, chain, contract].some((query) => query.isFetching);
  const load = () => {
    const symbol = ticker.trim().toUpperCase();
    if (!symbol) return;
    setTicker(symbol);
    if (symbol === lookup) {
      if (underlying.isError) void underlying.refetch();
      else if (expirations.isError) void expirations.refetch();
      return;
    }
    setLookup(symbol); setExpiration(""); setStrike(""); invalidate();
  };
  return <div className="option-picker">
    <div className="option-underlying">
      <label>Underlying ticker
        <input aria-label="Option underlying ticker" placeholder="e.g. NVDA, IREN, SPY" value={ticker}
          onChange={(e) => { setTicker(e.target.value.toUpperCase()); setLookup(""); setExpiration(""); setStrike(""); invalidate(); }}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.nativeEvent.isComposing) { e.preventDefault(); load(); } }} />
      </label>
      <Button type="button" disabled={!ticker.trim() || underlying.isFetching || expirations.isFetching} onClick={load}>
        {underlying.isFetching || expirations.isFetching ? "Loading…" : "Find expiries"}
      </Button>
    </div>
    <OptionContractFields state={state} invalidate={() => { setChainPreview(undefined); invalidate(); }} />
    <OptionPickerStatus state={state} preview={activePreview} pending={pending} onFillPremium={onFillPremium} />
    {cid && expiration && !showMiniChain && <div className="option-chain-bar">
      <Button type="button" className="option-secondary-btn" aria-expanded={false}
        onClick={() => setShowMiniChain(true)}>Show ±5 ATM mini-chain</Button>
    </div>}
    {showMiniChain && <MiniOptionChain underlyingConid={cid} expiration={expiration} selectedConid={selectedConid}
      onHide={() => setShowMiniChain(false)}
      onSelectLeg={(leg, pickedStrike) => {
        setChainPreview(miniLegToContractPreview(leg, cid!, lookup || ticker.trim().toUpperCase(), expiration, pickedStrike));
        setRight(leg.right === "C" ? "call" : "put");
        setStrike(String(pickedStrike));
        select(leg.conid);
        const fill = legFillPrice(leg);
        if (fill && onFillPremium) onFillPremium(fill, true);
      }} />}
  </div>;
}
