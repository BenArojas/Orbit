import { sidecarRequest, sidecarText } from "@/lib/sidecarClient";
import type { ReviewSnapshot, TradeJournal, TradeJournalUpdate, TradeReplayResponse } from "@/types/review";

export function getReview(signal?: AbortSignal): Promise<ReviewSnapshot> {
  return sidecarRequest("GET", "/engine/review", undefined, signal);
}

export function saveTradeJournal(planId: string, body: TradeJournalUpdate): Promise<TradeJournal> {
  return sidecarRequest("PUT", `/engine/review/trades/${encodeURIComponent(planId)}/journal`, body);
}

export function getTradeReplay(planId: string, signal?: AbortSignal): Promise<TradeReplayResponse> {
  return sidecarRequest("GET", `/engine/review/trades/${encodeURIComponent(planId)}/replay`, undefined, signal);
}

export function exportReviewLedger(format: "csv" | "json"): Promise<string> {
  return sidecarText(`/engine/review/export?format=${format}`);
}
