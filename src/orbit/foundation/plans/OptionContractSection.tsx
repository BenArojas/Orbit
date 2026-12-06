import { useState } from "react";
import { Button } from "@ui-sdk/react/button";
import type { Plan, Sized } from "./api";
import { OptionPicker } from "./OptionPicker";

export function OptionContractSection({ plan, conid, contract, select }: {
  plan?: Plan; conid: number; contract?: Sized; select: (conid: number) => void;
}) {
  const [manualConid, setManualConid] = useState(false);
  return <section className="option-editor-section"><h3>Contract</h3>
    {!plan && <OptionPicker select={select} invalidate={() => select(0)} />}
    {plan && <div className="option-summary"><strong>{contract?.symbol ?? `Contract ${conid}`}
      {contract?.expiry && ` · ${contract.expiry} · $${contract.strike} ${contract.right ?? ""}`}</strong></div>}
    {!plan && <div className="option-manual-conid">
      <Button type="button" className="option-inline-toggle" aria-expanded={manualConid} onClick={() => setManualConid((v) => !v)}>
        {manualConid ? "Hide manual contract ID" : "Enter contract ID manually"}
      </Button>
      {manualConid && <label className="option-contract-id">Contract ID
        <input type="number" min="1" step="1" placeholder="e.g. 756733" value={conid || ""}
          onChange={(event) => select(Number(event.target.value))} />
      </label>}
    </div>}
  </section>;
}
