import { useState } from "react";
import type { OptionContract } from "@/types/optionPicker";
import type { Plan, Sized } from "./api";
import { OptionPicker } from "./OptionPicker";

export function OptionContractSection({ plan, conid, contract, select, onFillPremium, onPickedChange }: {
  plan?: Plan; conid: number; contract?: Sized; select: (conid: number) => void;
  onFillPremium?: (price: string, auto?: boolean) => void; onPickedChange?: (picked: OptionContract | undefined) => void;
}) {
  const [manualConid, setManualConid] = useState(false);
  return <section className="option-editor-section">
    <h3>Contract</h3>
    {!plan && <OptionPicker selectedConid={conid} select={select} invalidate={() => select(0)}
      onFillPremium={onFillPremium} onPickedChange={onPickedChange} />}
    {plan && <div className="option-quote-card"><strong>{contract?.symbol ?? `Contract ${conid}`}
      {contract?.expiry && ` · ${contract.expiry} · $${contract.strike} ${contract.right ?? ""}`}</strong></div>}
    {!plan && <div className="option-manual-conid">
      <button type="button" className="option-manual-link" aria-expanded={manualConid} onClick={() => setManualConid((v) => !v)}>
        {manualConid ? "Hide manual contract ID" : "Enter contract ID manually"}
      </button>
      {manualConid && <label className="option-contract-id">Contract ID
        <input type="number" min="1" step="1" placeholder="e.g. 756733" value={conid || ""}
          onChange={(event) => select(Number(event.target.value))} />
      </label>}
    </div>}
  </section>;
}
