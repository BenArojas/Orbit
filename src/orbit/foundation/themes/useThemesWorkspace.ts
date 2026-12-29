import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { themesApi } from "@/services/themesApi";
import type {
  CustomThemePayload,
  ThemeThresholds,
  TrimEventPayload,
} from "@/types/themes";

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

  const logTrim = useMutation({
    mutationFn: (payload: TrimEventPayload) => themesApi.logTrim(payload),
    onSuccess: invalidateAll,
  });

  const updateThresholds = useMutation({
    mutationFn: (payload: ThemeThresholds) => themesApi.updateThresholds(payload),
    onSuccess: invalidateAll,
  });

  return { refresh, createCustom, updateCustom, deleteCustom, logTrim, updateThresholds };
}
