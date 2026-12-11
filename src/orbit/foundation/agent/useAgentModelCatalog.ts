import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { agentApi } from "@/services/agentApi";
import type { CredentialStatus, ProviderId } from "@/types/agent";
import { providerModelOptions } from "./providerModelCatalog";

export function agentModelCatalogKey(provider: ProviderId) {
  return ["agent", "models", provider] as const;
}

export function useAgentModelCatalog(provider: ProviderId, enabled: boolean) {
  return useQuery({
    queryKey: agentModelCatalogKey(provider),
    queryFn: async ({ signal }) => {
      const catalog = await agentApi.models(provider, signal);
      if (catalog.provider !== provider) throw new Error("The returned catalog belongs to a different provider.");
      return catalog;
    },
    enabled,
    staleTime: 5 * 60_000,
    gcTime: 30 * 60_000,
    retry: false,
  });
}

function catalogStatus(credential: CredentialStatus, catalog: ReturnType<typeof useAgentModelCatalog>) {
  if (credential === "missing") return "Save this provider’s API key to load its catalog. Showing built-in suggestions.";
  if (credential === "unavailable") return "Keychain is unavailable. Showing built-in suggestions.";
  if (catalog.isError || catalog.fetchStatus === "paused") {
    return catalog.data ? "Catalog unavailable. Showing cached models." : "Catalog unavailable. Showing built-in suggestions.";
  }
  if (catalog.isFetching && !catalog.data) return "Loading models from the provider…";
  if (catalog.data) return catalog.data.items.length ? "Provider catalog" : "The provider returned no models.";
  return "Showing built-in suggestions.";
}

export function useProviderModelChoices(provider: ProviderId, credential: CredentialStatus) {
  const [open, setOpen] = useState(false);
  const catalog = useAgentModelCatalog(provider, open && credential === "configured");
  return {
    models: (credential === "configured" ? catalog.data?.items : undefined) ?? providerModelOptions(provider),
    message: catalogStatus(credential, catalog),
    setOpen,
    retry: catalog.isError && credential === "configured" ? () => { void catalog.refetch(); } : undefined,
  };
}
