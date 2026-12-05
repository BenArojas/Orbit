import { sidecarRequest } from "@/lib/sidecarClient";
import type { PlanCorrelationResponse, PortfolioRiskResponse } from "@/types/portfolioRisk";

export const portfolioRiskApi = {
  risk: (includeMatrix = false) =>
    sidecarRequest<PortfolioRiskResponse>(
      "GET",
      `/engine/portfolio/risk?include_matrix=${includeMatrix ? "true" : "false"}`,
    ),
  correlation: (conid: number, threshold = 0.75) =>
    sidecarRequest<PlanCorrelationResponse>(
      "GET",
      `/engine/portfolio/correlation/${conid}?threshold=${threshold}`,
    ),
};
