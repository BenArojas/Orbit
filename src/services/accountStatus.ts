import { sidecarRequest } from "@/lib/sidecarClient";
import type { AccountStatus } from "@/types/accountStatus";

export function readAccountStatus(connectionId: string, signal: AbortSignal) {
  return sidecarRequest<AccountStatus>("GET", "/data/account/status?connection_id=" + encodeURIComponent(connectionId), undefined, signal);
}
