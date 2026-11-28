import { ArrowLeft } from "lucide-react";
import type { ReactNode } from "react";
import type { Candidate } from "./api";

export type StockView = "chart" | "compare";

export function StockWorkspaceHeader({ stock, view, onView, onBack, search }: {
  stock: Candidate; view: StockView; onView: (view: StockView) => void; onBack: () => void; search: ReactNode;
}) {
  return <header className="stock-workspace-header">
    <button className="stock-back" type="button" onClick={onBack}>
      <ArrowLeft aria-hidden="true" size={15} />Back to ideas
    </button>
    <div className="stock-identity"><h1>{stock.symbol}</h1>{stock.name && <p>{stock.name}</p>}</div>
    <div className="stock-view-bar">
      <nav className="stock-view-switch" aria-label="Stock views">
        <button type="button" aria-pressed={view === "chart"} onClick={() => onView("chart")}>Chart</button>
        <button type="button" aria-pressed={view === "compare"} onClick={() => onView("compare")}>Compare</button>
      </nav>
      {search}
    </div>
  </header>;
}
