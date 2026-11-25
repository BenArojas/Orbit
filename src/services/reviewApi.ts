import { sidecarRequest } from "@/lib/sidecarClient";
import type { ReviewSnapshot } from "@/types/review";

export function getReview(signal?: AbortSignal): Promise<ReviewSnapshot> {
  return sidecarRequest("GET", "/engine/review", undefined, signal);
}
