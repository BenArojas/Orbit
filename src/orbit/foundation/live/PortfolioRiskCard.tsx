import { useQuery } from "@tanstack/react-query";
import { portfolioRiskApi } from "@/services/portfolioRiskApi";
import type { PortfolioRiskResponse } from "@/types/portfolioRisk";
import { useFoundationPreferences } from "../preferences";

const dollars = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });

function CorrelationRow({ symbol, symbols, values }: {
  symbol: string; symbols: string[]; values: Record<string, number | null>;
}) {
  return <tr>
    <th scope="row">{symbol}</th>
    {symbols.map((column) => {
      const correlation = values[column] ?? null;
      return <td key={column}><span className="risk-matrix-value live-mono"
        data-diagonal={column === symbol || undefined}
        data-high={column !== symbol && correlation != null && correlation > 0.75 || undefined}>
        {correlation === null ? "—" : correlation.toFixed(2)}
      </span></td>;
    })}
  </tr>;
}

function MatrixTable({ matrix }: { matrix: Record<string, Record<string, number | null>> }) {
  const symbols = Object.keys(matrix);
  return <section className="risk-matrix-module" aria-label="Position correlation">
    <h3>Position correlation</h3>
    {symbols.length < 2 ? <p>Hold at least 2 stocks with daily history to view the correlation matrix.</p> : (
      <>
        <div className="risk-matrix-wrap">
          <table className="risk-matrix-table" aria-label="60-day position correlation matrix">
            <thead><tr><th scope="col">Symbol</th>{symbols.map((symbol) => <th scope="col" key={symbol}>{symbol}</th>)}</tr></thead>
            <tbody>{symbols.map((symbol) => <CorrelationRow key={symbol} symbol={symbol} symbols={symbols} values={matrix[symbol]} />)}</tbody>
          </table>
        </div>
        <p>Positive correlation means positions have tended to move in the same direction.</p>
      </>
    )}
  </section>;
}

function StopCoverage({ data }: { data: PortfolioRiskResponse }) {
  const uncovered = data.unprotected_positions;
  const measured = data.positions.some((position) => position.risk_at_stop != null);
  return <div className="portfolio-risk-metrics">
    <section>
      <h3>Protective stop coverage</h3>
      {uncovered > 0 ? <span className="live-warn-badge">
        {uncovered} stock {uncovered === 1 ? "position without" : "positions without"} full stop coverage
      </span> : <p>No uncovered stock positions reported</p>}
    </section>
    <section>
      <h3>Measured risk at covered quantities</h3>
      <strong className="portfolio-risk-value live-mono">{measured ? dollars.format(data.total_heat_dollars) : "Unavailable"}</strong>
      {measured && data.total_heat_pct_nlv != null && <p>{data.total_heat_pct_nlv.toFixed(2)}% of account</p>}
      {uncovered > 0 && <p>Uncovered quantities are outside the stop-based estimate.</p>}
    </section>
    <section><h3>SPY sensitivity</h3><p>{data.spy_1pct_summary}</p></section>
  </div>;
}

function SectorWarnings({ data }: { data: PortfolioRiskResponse }) {
  if (!data.sector_warnings.length) return null;
  return <p className="live-catchup-lock" role="alert">
    <strong>Sector concentration warning:</strong>{" "}
    {data.sector_warnings.map(({ sector, weight_pct }) => `${sector} (${weight_pct.toFixed(1)}%)`).join(", ")} exceed{" "}
    {data.sector_concentration_threshold_pct.toFixed(0)}% of your portfolio.
  </p>;
}

export function PortfolioRiskCard({ enabled = true, scope, showCached = false }: {
  enabled?: boolean;
  scope?: string;
  showCached?: boolean;
}) {
  const showMatrix = useFoundationPreferences((state) => state.showPortfolioRiskMatrix || state.proDetails);
  const { data, isError } = useQuery({
    queryKey: ["portfolio", "risk", showMatrix, scope],
    queryFn: () => portfolioRiskApi.risk(showMatrix),
    enabled,
    staleTime: 30_000,
    retry: false,
  });
  if ((!enabled && !showCached) || !data) return null;
  const matrix = showMatrix ? data.correlation_matrix : null;
  return <section className="foundation-card portfolio-risk-card" aria-label="Portfolio risk and exposure">
    <header className="portfolio-risk-head">
      <div><h2>Portfolio Risk Lens</h2><p>Exposure across open positions and protective stops.</p></div>
      {(!enabled || isError) && <span className="live-warn-badge">Cached snapshot</span>}
    </header>
    <div className="portfolio-risk-layout" data-matrix={Boolean(matrix)}>
      <StopCoverage data={data} />
      {matrix && <MatrixTable matrix={matrix} />}
    </div>
    <SectorWarnings data={data} />
  </section>;
}
