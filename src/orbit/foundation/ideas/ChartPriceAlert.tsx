import { useVisibleControls } from "../agent/useVisibleControls";
import type { AgentAlertProposal } from "@/types/agentReview";
import type { RegisterChartAlert } from "@/types/chartAlertPreparation";
import { useChartAlertPreparation } from "./useChartAlertPreparation";
import { useCallback, useRef, useState } from "react";
import { Popover } from "@base-ui/react/popover";
import { Button } from "@ui-sdk/react/button";
import { Bell, X } from "lucide-react";
import { toast } from "sonner";
import { Picker } from "../components/Picker";
import { errorText, type Candidate } from "./api";
import { usePriceAlert, type PriceAlertDirection } from "./usePriceAlert";

const directions = [{ items: [
  { value: "crosses_above", label: "Crosses above" },
  { value: "crosses_below", label: "Crosses below" },
] }] as const;

function useAlertForm(stock: Candidate, initialPrice?: number, register?: RegisterChartAlert) {
  const [open, setOpen] = useState(false);
  const [price, setPrice] = useState("");
  const [direction, setDirection] = useState<PriceAlertDirection>("crosses_above");
  const [dirty, setDirty] = useState(false);
  const save = usePriceAlert(stock, () => {
    setOpen(false);
    setPrice("");
    setDirty(false);
    setDirection("crosses_above");
    toast.success(`${stock.symbol} alert added`);
  });

  const fill = useCallback((proposal: AgentAlertProposal) => {
    setPrice(String(proposal.price));
    setDirection(proposal.direction);
    setDirty(true);
    setOpen(true);
  }, []);
  useChartAlertPreparation(register, stock.conid, !open && !dirty && !save.isPending, fill);

  function changeOpen(next: boolean) {
    if (next && !dirty && !price && initialPrice !== undefined) setPrice(String(initialPrice));
    setOpen(next);
  }

  return { open, changeOpen, save, price, direction,
    changePrice: (value: string) => { setDirty(true); setPrice(value); },
    changeDirection: (value: PriceAlertDirection) => { setDirty(true); setDirection(value); },
  };
}

export function ChartPriceAlert({ stock, initialPrice, register }: {
  stock: Candidate; initialPrice?: number; register?: RegisterChartAlert;
}) {
  const anchor = useRef<HTMLDivElement>(null);
  const priceField = useRef<HTMLInputElement>(null);
  const { open, changeOpen, save, price, direction, changePrice, changeDirection } = useAlertForm(stock, initialPrice, register);
  useVisibleControls("priceAlert", open && "alertPrice", open && "alertDirection", open && !save.isPending && "createAlert");
  return <div className="chart-alert-anchor" ref={anchor}>
    <Popover.Root open={open} onOpenChange={changeOpen}>
      <Popover.Trigger type="button" aria-label="Price alert" title="Price alert" className="chart-alert-bell">
        <Bell size={17} aria-hidden="true" />
      </Popover.Trigger>
      <Popover.Portal container={anchor}>
        <Popover.Positioner align="end" sideOffset={7} collisionPadding={12} className="chart-alert-positioner">
          <Popover.Popup className="chart-alert-popup" initialFocus={priceField}>
            <div className="chart-alert-heading"><Popover.Title>Alert for {stock.symbol}</Popover.Title>
              <Popover.Close type="button" aria-label="Close alert"><X size={15} aria-hidden="true" /></Popover.Close>
            </div>
            <form onSubmit={(event) => { event.preventDefault(); if (!save.isPending) save.mutate({ direction, price }); }}>
              <div className="chart-alert-fields">
                <Picker label="Direction" value={direction} groups={directions} onChange={changeDirection} />
                <label>Price ($)<input ref={priceField} name="price" type="number" inputMode="decimal"
                  min="0.00000001" step="any" required value={price} onChange={(event) => changePrice(event.target.value)} /></label>
              </div>
              <Popover.Description>Uses 5-minute closes while Orbit and Gateway are running.</Popover.Description>
              {save.error && <p role="alert">{errorText(save.error)}</p>}
              <div className="chart-alert-footer"><Button type="submit" disabled={save.isPending}>
                {save.isPending ? "Creating…" : "Create alert"}
              </Button></div>
            </form>
          </Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  </div>;
}
