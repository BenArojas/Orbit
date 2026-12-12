import { useEffect, useState } from "react";
import { Button } from "@ui-sdk/react/button";
import type { OptionPosition } from "@/types/liveOptions";
import type { OptionExitPreview, OptionExitResult } from "@/types/optionManagement";
import { fmtMoney, fmtSignedMoney, liveError } from "../api";
import { isWorkingOptionExit, type useOptionManagement } from "../useOptionManagement";

type Management = ReturnType<typeof useOptionManagement>;

const labels: Record<OptionExitResult["status"], string> = {
  reserved: "Waiting for broker acknowledgement",
  working: "Working at IBKR",
  partially_filled: "Partially filled",
  cancel_pending: "Cancellation pending",
  uncertain: "Check order status at IBKR",
  filled: "Filled",
  canceled: "Canceled",
  not_sent: "Order not sent",
};

function unitLabel(quantity: number) {
  return `${quantity} ${quantity === 1 ? "unit" : "units"}`;
}

function TicketStatus({ result, management }: { result: OptionExitResult; management: Management }) {
  const [confirm, setConfirm] = useState(false);
  return <div className="option-exit-status">
    <div role="status"><strong>{labels[result.status]}</strong>
      <p>{result.filled_quantity == null ? `${result.quantity} requested`
        : `${result.filled_quantity} of ${result.quantity} filled`} · {fmtMoney(result.limit_price)} limit</p>
      {result.reason && <p>{result.reason}</p>}
    </div>
    <div className="option-exit-actions">
      {result.can_cancel && !confirm && <Button type="button" onClick={() => setConfirm(true)}>Cancel working exit…</Button>}
      {result.can_cancel && confirm && <>
        <Button type="button" disabled={management.cancel.isPending} onClick={() => management.cancel.mutate(
          { plan_id: result.plan_id, order_ref: result.order_ref, confirmed: true },
        )}>Confirm cancellation</Button>
        <Button type="button" onClick={() => setConfirm(false)}>Keep working</Button>
      </>}
      {isWorkingOptionExit(result.status) && <Button type="button" disabled={management.status.isFetching}
        onClick={() => void management.status.refetch()}>Refresh order status</Button>}
    </div>
  </div>;
}

function usePreviewExpired(expiry: string) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const finish = Date.parse(expiry);
    const timer = setTimeout(() => setNow(Date.now()), Math.max(0, finish - Date.now()));
    return () => clearTimeout(timer);
  }, [expiry]);
  return Math.max(now, Date.now()) >= Date.parse(expiry);
}

function TicketReview({ preview, management }: { preview: OptionExitPreview; management: Management }) {
  const [confirmed, setConfirmed] = useState(false);
  const [key] = useState(() => crypto.randomUUID());
  const expired = usePreviewExpired(preview.expires_at);
  const metrics = [
    ["Limit credit", fmtMoney(preview.limit_price)], ["Gross proceeds", fmtMoney(preview.gross_proceeds)],
    ["Estimated gross P&L", fmtSignedMoney(preview.gross_pnl)],
    ["Remaining position", unitLabel(preview.remaining_quantity)],
  ];
  return <div className="option-exit-review" aria-label="Paper exit preview">
    <p>{preview.symbol} · {preview.quantity} of {unitLabel(preview.open_quantity)} · {preview.exchange} · DAY limit</p>
    <dl>{metrics.map(([label, value], index) => <div key={label}>
      <dt>{label}</dt><dd data-tone={index === 2 ? (Number(preview.gross_pnl) < 0 ? "loss" : "gain") : undefined}>{value}</dd>
      {index === 3 && <small>{fmtMoney(preview.remaining_debit)} entry debit</small>}
    </div>)}</dl>
    <p>Live bid / ask {fmtMoney(preview.bid)} / {fmtMoney(preview.ask)} · Tick {fmtMoney(preview.min_tick)} · Before fees</p>
    <div className="option-exit-confirm-row">{expired ? <p role="status">Preview expired. Request a new preview.</p>
      : <label className="option-exit-confirm">
        <input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />
        Confirm this paper DAY limit exit
      </label>}
    <Button type="button" disabled={expired || !confirmed || management.submit.isPending} onClick={() => management.submit.mutate({
      plan_id: preview.plan_id, quantity: preview.quantity, limit_price: preview.limit_price,
      preview_token: preview.preview_token, idempotency_key: key, confirmed: true,
    })}>Submit paper exit</Button></div>
  </div>;
}

function TicketEntry({ planId, position, management }: { planId: string; position: OptionPosition; management: Management }) {
  const [quantity, setQuantity] = useState(String(position.quantity ?? "1"));
  const [limit, setLimit] = useState(position.mark ?? "");
  const valid = Number.isInteger(Number(quantity)) && Number(quantity) > 0 && Number(quantity) <= Number(position.quantity)
    && Number.isFinite(Number(limit)) && Number(limit) > 0;
  const preview = management.preview.data;
  const matches = preview && preview.quantity === Number(quantity) && Number(preview.limit_price) === Number(limit);
  const reset = () => { management.preview.reset(); management.submit.reset(); };
  return <>
    <form className="option-exit-form" onSubmit={(event) => {
      event.preventDefault();
      if (valid) management.preview.mutate({ plan_id: planId, quantity: Number(quantity), limit_price: limit });
    }}>
      <label>{position.kind === "option_spread" ? "Spread units" : "Option contracts"}
        <input type="number" required min="1" max={Number(position.quantity)} step="1" value={quantity}
          disabled={management.submit.isPending} onChange={(event) => { setQuantity(event.target.value); reset(); }} />
      </label>
      <label>Limit credit per unit
        <input type="number" required min="0.0001" step="any" value={limit}
          disabled={management.submit.isPending} onChange={(event) => { setLimit(event.target.value); reset(); }} />
      </label>
      <Button type="submit" disabled={!valid || management.preview.isPending || management.submit.isPending}>
        {management.preview.isPending ? "Checking…" : "Preview paper exit"}
      </Button>
    </form>
    {matches && <TicketReview key={preview.preview_token} preview={preview} management={management} />}
  </>;
}

export function OptionExitTicket({ planId, position, management, onClose }: {
  planId: string; position: OptionPosition; management: Management; onClose: () => void;
}) {
  const result = management.status.data?.active;
  const pending = isWorkingOptionExit(result?.status);
  const error = management.submit.error ?? management.cancel.error ?? management.preview.error;
  return <section className="option-exit-ticket" aria-label="Paper option exit">
    <header><h3>Paper option exit</h3>
      {pending ? <span className="option-exit-paper-badge">Paper · DAY limit</span>
        : <Button type="button" onClick={onClose} disabled={management.submit.isPending}>Close ticket</Button>}
    </header>
    {result && <TicketStatus key={result.order_ref} result={result} management={management} />}
    {!pending && position.state === "open" && <TicketEntry key={result?.order_ref ?? planId}
      planId={planId} position={position} management={management} />}
    {error && <p role="alert">{liveError(error)}</p>}
  </section>;
}
