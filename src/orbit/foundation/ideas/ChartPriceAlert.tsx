import { useRef, useState } from "react";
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

export function ChartPriceAlert({ stock, initialPrice }: { stock: Candidate; initialPrice?: number }) {
  const anchor = useRef<HTMLDivElement>(null);
  const priceField = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false);
  const [price, setPrice] = useState("");
  const [direction, setDirection] = useState<PriceAlertDirection>("crosses_above");
  const save = usePriceAlert(stock, () => {
    setOpen(false);
    setPrice("");
    toast.success(`${stock.symbol} alert added`);
  });

  function changeOpen(next: boolean) {
    if (next && !price && initialPrice !== undefined) setPrice(String(initialPrice));
    setOpen(next);
  }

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
                <Picker label="Direction" value={direction} groups={directions} onChange={setDirection} />
                <label>Price ($)<input ref={priceField} name="price" type="number" inputMode="decimal"
                  min="0.00000001" step="any" required value={price} onChange={(event) => setPrice(event.target.value)} /></label>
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
