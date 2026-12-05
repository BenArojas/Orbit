import { useQuery } from "@tanstack/react-query";
import { portfolioRiskApi } from "@/services/portfolioRiskApi";

export function PlanCorrelationWarning({ conid }: { conid: number }) {
  const query = useQuery({
    queryKey: ["portfolio", "correlation", conid],
    queryFn: () => portfolioRiskApi.correlation(conid, 0.75),
    enabled: conid > 0,
    staleTime: 60_000,
    retry: false,
  });

  if (!query.data?.has_warning || !query.data.summary) return null;

  return (
    <div className="plan-correlation-warning" role="alert">
      <strong>Correlation warning:</strong> {query.data.summary}
    </div>
  );
}
