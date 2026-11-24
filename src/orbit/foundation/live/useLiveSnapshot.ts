import { useQuery } from "@tanstack/react-query";
import { liveApi } from "./api";
import { LIVE_KEY } from "./liveKeys";

export function useLiveSnapshot() {
  return useQuery({
    queryKey: LIVE_KEY,
    queryFn: liveApi.snapshot,
    retry: false,
    refetchInterval: 5000,
    refetchIntervalInBackground: false,
  });
}
