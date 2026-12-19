import { ArrowLeft } from "lucide-react";
import type { ReactNode } from "react";
import { CatalystBadge } from "../components/CatalystBadge";
import type { Candidate } from "./api";
import "./compactStockChart.css";

export type StockView = "chart" | "compare";

export function StockWorkspaceHeader({ stock, view, onView, onBack, search, watchlistAction }: {
  stock: Candidate; view: StockView; onView: (view: StockView) => void; onBack: () => void; search: ReactNode; watchlistAction?: ReactNode;
}) {
  return <header className="stock-workspace-header" data-view={view}>
    <button className="stock-back" type="button" onClick={onBack}>
      <ArrowLeft aria-hidden="true" size={15} />Back to ideas
    </button>
    <div className="stock-identity">
      <div className="stock-title">
        <h1>{stock.symbol}</h1>
        {stock.name && <p title={stock.name}>{stock.name}</p>}
        <CatalystBadge conid={stock.conid} symbol={stock.symbol} />
      </div>
      {watchlistAction}
    </div>
    <div className="stock-view-bar">
      <nav className="stock-view-switch" aria-label="Stock views">
        <button type="button" aria-pressed={view === "chart"} onClick={() => onView("chart")}>Chart</button>
        <button type="button" aria-pressed={view === "compare"} onClick={() => onView("compare")}>Compare</button>
      </nav>
      {search}
    </div>
  </header>;
}
