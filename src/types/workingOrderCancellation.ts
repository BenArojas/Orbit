export interface WorkingOrderCancellationStatus {
  order_id: number;
  status: string | null;
}

export type WorkingOrderCancellationOutcome = "cancelled" | "filled" | "inactive";

export interface HoldingProtectionUpdate {
  phase: "pending" | "refreshing";
  price: number | null;
}
