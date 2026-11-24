import type { Plan } from "./api";

export function makeIdempotencyKey(plan: Plan, checkedAt?: string) {
  return `orbit-${plan.id.slice(0, 12)}-r${plan.revision}-${(checkedAt ?? String(Date.now())).replace(/[^a-zA-Z0-9]/g, "").slice(-16)}`;
}
