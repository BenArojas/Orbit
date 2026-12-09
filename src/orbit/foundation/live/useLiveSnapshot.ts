import { useQuery } from "@tanstack/react-query";
import { liveApi } from "./api";
import { LIVE_KEY } from "./liveKeys";
import { useCacheAccountSnapshot } from "./useCachedAccountSnapshot";

export function useLiveSnapshot(scope?: string, enabled = true, isLive = false) {
  const live = useQuery({
    queryKey: [...LIVE_KEY, scope],
    queryFn: liveApi.snapshot,
    enabled,
    retry: false,
    staleTime: 0,
    refetchInterval: 5000,
    refetchIntervalInBackground: false,
  });
  const currentSnapshot = live.isFetchedAfterMount && !live.isError ? live.data : undefined;
  useCacheAccountSnapshot(scope, currentSnapshot, isLive);
  return { query: live, currentSnapshot };
}
