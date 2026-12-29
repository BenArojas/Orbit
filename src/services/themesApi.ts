import { sidecarRequest } from "@/lib/sidecarClient";
import type {
  CustomThemePayload,
  CustomThemeRecord,
  ThemeDetailResponse,
  ThemeHoldsResponse,
  ThemesBoardResponse,
  ThemeThresholds,
  TrimEventPayload,
  TrimEventRecord,
} from "@/types/themes";

export const themesApi = {
  board: () => sidecarRequest<ThemesBoardResponse>("GET", "/themes/board"),
  detail: (themeId: string) =>
    sidecarRequest<ThemeDetailResponse>("GET", `/themes/${encodeURIComponent(themeId)}`),
  holds: () => sidecarRequest<ThemeHoldsResponse>("GET", "/themes/holds"),
  refresh: (themeId?: string) => {
    const query = themeId ? `?theme_id=${encodeURIComponent(themeId)}` : "";
    return sidecarRequest<ThemesBoardResponse>("POST", `/themes/refresh${query}`);
  },
  createCustom: (payload: CustomThemePayload) =>
    sidecarRequest<CustomThemeRecord>("POST", "/themes/custom", payload),
  updateCustom: (themeId: string, payload: CustomThemePayload) =>
    sidecarRequest<CustomThemeRecord>("PUT", `/themes/custom/${encodeURIComponent(themeId)}`, payload),
  deleteCustom: (themeId: string) =>
    sidecarRequest<{ deleted: boolean }>("DELETE", `/themes/custom/${encodeURIComponent(themeId)}`),
  logTrim: (payload: TrimEventPayload) =>
    sidecarRequest<TrimEventRecord>("POST", "/themes/trims", payload),
  updateThresholds: (payload: ThemeThresholds) =>
    sidecarRequest<ThemeThresholds>("PUT", "/themes/thresholds", payload),
};
