import { useEffect } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { BrokerStatus } from "@/types/brokerConnection";
import type { LiveSnapshot } from "./api";

const cacheKey = ["last-connected-account-snapshot"] as const;

export interface ScopedAccountSnapshot {
  isLive: boolean;
  scope: string;
  snapshot: LiveSnapshot;
}

export function accountSnapshotScope(connection: BrokerStatus | undefined): string | undefined {
  if (!connection?.connected) return undefined;
  return connection.connection_id ?? `${connection.account_mode}:${connection.connected_port}`;
}

export function isLiveBrokerConnection(connection: BrokerStatus | undefined): boolean {
  return connection?.connected === true && (connection.account_mode === "live"
    || connection.connected_port === 4001 || connection.connected_port === 7496);
}

export function useCacheAccountSnapshot(scope: string | undefined, snapshot: LiveSnapshot | undefined, isLive: boolean): void {
  const client = useQueryClient();
  useEffect(() => {
    if (scope && snapshot?.connected) {
      client.setQueryData<ScopedAccountSnapshot>(cacheKey, { scope, snapshot, isLive });
    }
  }, [client, scope, snapshot, isLive]);
}

export function useCachedAccountSnapshot(connection: BrokerStatus | undefined): ScopedAccountSnapshot | undefined {
  const client = useQueryClient();
  const { data } = useQuery({
    queryKey: cacheKey,
    queryFn: () => client.getQueryData<ScopedAccountSnapshot>(cacheKey) ?? null,
    enabled: false,
    gcTime: Infinity,
  });
  return (!connection?.connected || accountSnapshotScope(connection) === data?.scope) ? data ?? undefined : undefined;
}
