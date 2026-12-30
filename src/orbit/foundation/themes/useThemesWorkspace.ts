import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { themesApi } from "@/services/themesApi";
import type {
  CustomThemePayload,
  ThemeThresholds,
} from "@/types/themes";
import { liveApi } from "../live/api";

export interface LiveTrimRequest {
  symbol: string;
  conid: number | null;
  planId: string | null;
  fraction: "0.25" | "0.30" | "0.50";
}

export const themesQueryKeys = {
  board: ["themes", "board"] as const,
  detail: (themeId: string | null) => ["themes", "detail", themeId] as const,
  holds: ["themes", "holds"] as const,
};

export function useThemesBoard() {
  return useQuery({
    queryKey: themesQueryKeys.board,
    queryFn: themesApi.board,
    staleTime: 30_000,
  });
}

export function useThemeDetail(themeId: string | null) {
  return useQuery({
    queryKey: themesQueryKeys.detail(themeId),
    queryFn: () => themesApi.detail(themeId!),
    enabled: Boolean(themeId),
    staleTime: 30_000,
  });
}

export function useThemeHolds(enabled = true) {
  return useQuery({
    queryKey: themesQueryKeys.holds,
    queryFn: themesApi.holds,
    enabled,
    staleTime: 30_000,
  });
}

export function useThemesMutations() {
  const qc = useQueryClient();
  const invalidateAll = () => {
    void qc.invalidateQueries({ queryKey: ["themes"] });
  };

  const refresh = useMutation({
    mutationFn: (themeId?: string) => themesApi.refresh(themeId),
    onSuccess: invalidateAll,
  });

  const createCustom = useMutation({
    mutationFn: (payload: CustomThemePayload) => themesApi.createCustom(payload),
    onSuccess: invalidateAll,
  });

  const updateCustom = useMutation({
    mutationFn: ({ id, payload }: { id: string; payload: CustomThemePayload }) =>
      themesApi.updateCustom(id, payload),
    onSuccess: invalidateAll,
  });

  const deleteCustom = useMutation({
    mutationFn: (id: string) => themesApi.deleteCustom(id),
    onSuccess: invalidateAll,
  });

  const liveTrim = useMutation({
    mutationFn: async (payload: LiveTrimRequest) => {
      if (payload.planId) {
        const res = await liveApi.partialTrim(payload.planId, payload.fraction);
        return { symbol: payload.symbol, trimmed_quantity: res.trimmed_quantity, surviving_quantity: res.surviving_quantity };
      }
      if (payload.conid !== null) {
        const res = await liveApi.trimHolding(payload.conid, payload.fraction);
        return { symbol: res.symbol, trimmed_quantity: res.trimmed_quantity, surviving_quantity: res.surviving_quantity };
      }
      throw new Error(`Missing IBKR contract ID for ${payload.symbol}`);
    },
    onSuccess: () => {
      invalidateAll();
      void qc.invalidateQueries({ queryKey: ["live"] });
    },
  });

  const updateThresholds = useMutation({
    mutationFn: (payload: ThemeThresholds) => themesApi.updateThresholds(payload),
    onSuccess: invalidateAll,
  });

  return { refresh, createCustom, updateCustom, deleteCustom, liveTrim, updateThresholds };
}
