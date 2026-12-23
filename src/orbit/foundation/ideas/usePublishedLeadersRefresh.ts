import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { parallaxApi } from "@/modules/parallax/api";
import { analysisKey, type CandidatePool } from "./api";

const candidatesKey = ["ideas", "candidates"] as const;

async function refreshPublishedLeaders(client: QueryClient, automatic: boolean, signal?: AbortSignal) {
  const previous = client.getQueryData<CandidatePool>(candidatesKey)?.rs;
  const result = await parallaxApi.refreshRSLeaders(signal, automatic);
  const updated = !previous || result.source_revision !== previous.source_revision || result.items.length !== previous.items.length;
  const statusChanged = result.status !== previous?.status || result.freshness !== previous?.freshness;
  if (!automatic || updated || statusChanged || result.checked_at !== previous?.checked_at) {
    await client.invalidateQueries({ queryKey: candidatesKey });
  }
  if (updated || statusChanged) await client.invalidateQueries({ queryKey: analysisKey });
  return { result, updated };
}

export function useAutomaticPublishedLeadersRefresh(enabled: boolean) {
  const client = useQueryClient();
  useQuery({
    queryKey: ["ideas", "automatic-leader-check"], queryFn: () => refreshPublishedLeaders(client, true),
    enabled, staleTime: 5 * 60_000, refetchInterval: enabled ? 15 * 60_000 : false,
    retry: false, refetchOnWindowFocus: false, refetchOnReconnect: false,
  });
}

export function usePublishedLeadersRefresh() {
  const client = useQueryClient();
  return useMutation({ mutationFn: () => refreshPublishedLeaders(client, false) });
}

export function useComputeLocalRSLeaders() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const result = await parallaxApi.computeLocalRSLeaders();
      await Promise.all([
        client.invalidateQueries({ queryKey: candidatesKey }),
        client.invalidateQueries({ queryKey: analysisKey }),
      ]);
      return result;
    },
  });
}

export function useImportRSLeaders() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({ csvText, sourceLabel }: { csvText: string; sourceLabel?: string }) => {
      const result = await parallaxApi.importRSLeaders(csvText, sourceLabel);
      await Promise.all([
        client.invalidateQueries({ queryKey: candidatesKey }),
        client.invalidateQueries({ queryKey: analysisKey }),
      ]);
      return result;
    },
  });
}
