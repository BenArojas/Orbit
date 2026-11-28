import { ArrowRight, ChartNoAxesCombined, GitFork } from "lucide-react";
import { Link } from "react-router-dom";

export function PlansEmptyState({ onStock, onOption }: { onStock: () => void; onOption: () => void }) {
  return <section className="plans-empty" aria-labelledby="plans-empty-title">
    <header><h2 id="plans-empty-title">No plans yet</h2><p>Start with a stock or an option.</p></header>
    <div className="plans-empty-choices">
      <button type="button" onClick={onStock}><span className="plan-type-icon"><ChartNoAxesCombined aria-hidden="true" size={18} /></span>
        <span><strong>Plan a stock</strong><small>Set entry, stop, and targets beside the chart.</small></span><ArrowRight aria-hidden="true" size={16} /></button>
      <button type="button" onClick={onOption}><span className="plan-type-icon option"><GitFork aria-hidden="true" size={18} /></span>
        <span><strong>Plan an option</strong><small>Choose a long call or put and set your premium.</small></span><ArrowRight aria-hidden="true" size={16} /></button>
    </div>
    <Link to="/ideas" className="plans-browse">Browse Ideas <ArrowRight aria-hidden="true" size={13} /></Link>
  </section>;
}
