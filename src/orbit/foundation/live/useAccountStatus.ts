import { skipToken, useQuery } from "@tanstack/react-query";
import { useMatch } from "react-router-dom";
import { readAccountStatus } from "@/services/accountStatus";
import type { BrokerStatus } from "@/types/brokerConnection";
import { isLiveBrokerConnection, useCachedAccountSnapshot } from "./useCachedAccountSnapshot";
import { LIVE_KEY } from "./liveKeys";
import { liveApi } from "./api";

export function useAccountStatus(connection: BrokerStatus | undefined) {
  const onLive = useMatch("/live/*") !== null;
  const cached = useCachedAccountSnapshot(connection);
  const id = connection?.connected && !isLiveBrokerConnection(connection) ? connection.connection_id : undefined;
  const live = useQuery({ queryKey: [...LIVE_KEY, id], queryFn: liveApi.snapshot, enabled: false });
  const status = useQuery({
    queryKey: ["account-status", id],
    queryFn: id && !onLive ? ({ signal }) => readAccountStatus(id, signal) : skipToken,
    retry: false,
    staleTime: 5000,
    refetchInterval: 7500,
    refetchIntervalInBackground: false,
  });
  const snapshot = cached?.snapshot;
  const summary = status.data;
  const summaryTime = Date.parse(summary?.checked_at ?? "") || status.dataUpdatedAt;
  const latest = summary && (!snapshot || summaryTime >= Date.parse(snapshot.checked_at));
  const failedRead = status.isError && (!snapshot || status.errorUpdatedAt >= Date.parse(snapshot.checked_at));
  return {
    snapshot: latest ? summary : snapshot,
    isLive: cached?.isLive,
    loading: onLive ? live.isFetching : status.isFetching,
    failed: onLive ? live.isError || live.data?.connected === false : failedRead,
  };
}
