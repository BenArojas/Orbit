import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { agentApi } from "@/services/agentApi";
import type { AgentSettings, ProviderId } from "@/types/agent";
import { agentModelCatalogKey } from "./useAgentModelCatalog";

const STATUS_KEY = ["agent", "status"] as const;

export function useAgentRuntime() {
  return useQuery({ queryKey: STATUS_KEY, queryFn: ({ signal }) => agentApi.status(signal),
    staleTime: 10_000, retry: false });
}

export function useAgentSettings() {
  const client = useQueryClient();
  return useMutation({ mutationFn: (value: AgentSettings) => agentApi.settings(value),
    onSuccess: () => client.invalidateQueries({ queryKey: STATUS_KEY }) });
}

export function useAgentKey(provider: ProviderId) {
  const client = useQueryClient();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const lock = useRef(false);
  async function change(key?: string) {
    if (lock.current) return;
    lock.current = true;
    setPending(true);
    setError("");
    try {
      if (key === undefined) await agentApi.removeKey(provider);
      else await agentApi.saveKey(provider, key);
      const catalog = { queryKey: agentModelCatalogKey(provider), exact: true };
      await client.cancelQueries(catalog);
      client.removeQueries(catalog);
      await client.invalidateQueries({ queryKey: STATUS_KEY });
    } catch {
      setError("Could not update the macOS Keychain. Try again.");
    } finally {
      lock.current = false;
      setPending(false);
    }
  }
  return { pending, error, change };
}
