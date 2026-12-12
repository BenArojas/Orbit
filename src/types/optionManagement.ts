export interface OptionExitRequest {
  plan_id: string;
  quantity: number;
  limit_price: string;
}

export interface ConfirmedOptionExit extends OptionExitRequest {
  preview_token: string;
  idempotency_key: string;
  confirmed: true;
}

export interface CancelOptionExit {
  plan_id: string;
  order_ref: string;
  confirmed: true;
}

export interface OptionExitPreview extends OptionExitRequest {
  symbol: string;
  open_quantity: number;
  remaining_quantity: number;
  min_tick: string;
  bid: string;
  ask: string;
  gross_proceeds: string;
  gross_pnl: string;
  remaining_debit: string;
  exchange: string;
  expires_at: string;
  preview_token: string;
  order_type: "LMT";
  tif: "DAY";
  paper_only: true;
}

export interface OptionExitResult extends OptionExitRequest {
  order_ref: string;
  status: "reserved" | "working" | "partially_filled" | "cancel_pending" | "uncertain" | "filled" | "canceled" | "not_sent";
  filled_quantity: number | null;
  order_id: number | null;
  can_cancel: boolean;
  reason: string | null;
  paper_only: true;
}

export interface OptionExitStatus {
  available: boolean;
  active: OptionExitResult | null;
  reason: string | null;
}
