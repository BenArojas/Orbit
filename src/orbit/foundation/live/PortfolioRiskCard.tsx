import { useQuery } from "@tanstack/react-query";
import { portfolioRiskApi } from "@/services/portfolioRiskApi";
import type { PortfolioRiskResponse } from "@/types/portfolioRisk";
import { useFoundationPreferences } from "../preferences";

function fmtDollar(n: number): string {
  return `$${Math.abs(n).toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
}

function MatrixTable({ matrix }: { matrix: Record<string, Record<string, number | null>> }) {
  const symbols = Object.keys(matrix);
  if (symbols.length < 2) return <p>Hold at least 2 stocks with daily history to view the correlation matrix.</p>;
  return (
    <div className="risk-matrix-wrap">
      <table className="risk-matrix-table" aria-label="60-day position correlation matrix">
        <thead>
          <tr>
            <th>Symbol</th>
            {symbols.map((s) => <th key={s}>{s}</th>)}
          </tr>
        </thead>
        <tbody>
          {symbols.map((rowSym) => (
            <tr key={rowSym}>
              <th>{rowSym}</th>
              {symbols.map((colSym) => {
                const v = matrix[rowSym]?.[colSym];
                const high = rowSym !== colSym && v !== null && v > 0.75;
                return (
                  <td key={colSym} data-high={high || undefined}>
                    {v === null ? "—" : v.toFixed(2)}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function RiskSummaryBody({ data, showMatrix }: { data: PortfolioRiskResponse; showMatrix: boolean }) {
  return (
    <>
      <div className="portfolio-risk-metrics">
        <div>
          <span>Total portfolio heat (if all stops hit)</span>
          <strong>
            {fmtDollar(data.total_heat_dollars)}
            {data.total_heat_pct_nlv !== null ? ` (${data.total_heat_pct_nlv.toFixed(2)}% of account)` : ""}
          </strong>
          {data.unprotected_positions > 0 && (
            <small role="alert">
              {data.unprotected_positions} stock {data.unprotected_positions === 1 ? "position has" : "positions have"} no protective stop.
            </small>
          )}
        </div>
        <div>
          <span>Market sensitivity (SPY beta)</span>
          <strong>{data.spy_1pct_summary}</strong>
        </div>
      </div>

      {data.sector_warnings.length > 0 && (
        <div className="risk-warning-banner" role="alert">
          <strong>Sector concentration warning:</strong>{" "}
          {data.sector_warnings.map((s) => `${s.sector} (${s.weight_pct.toFixed(1)}%)`).join(", ")} exceed{" "}
          {data.sector_concentration_threshold_pct.toFixed(0)}% of your portfolio.
        </div>
      )}

      {showMatrix && data.correlation_matrix && <MatrixTable matrix={data.correlation_matrix} />}
    </>
  );
}

export function PortfolioRiskCard({ enabled = true }: { enabled?: boolean }) {
  const showMatrix = useFoundationPreferences((s) => s.showPortfolioRiskMatrix || s.proDetails);
  const query = useQuery({
    queryKey: ["portfolio", "risk", showMatrix],
    queryFn: () => portfolioRiskApi.risk(showMatrix),
    enabled,
    staleTime: 30_000,
    retry: false,
  });

  if (!enabled || query.isPending || query.error || !query.data) return null;

  return (
    <section className="foundation-card portfolio-risk-card" aria-label="Portfolio risk and exposure">
      <header className="portfolio-risk-head">
        <h2>Portfolio Risk Lens</h2>
        <span>Plain-English exposure across open positions &amp; stops</span>
      </header>
      <RiskSummaryBody data={query.data} showMatrix={showMatrix} />
    </section>
  );
}
