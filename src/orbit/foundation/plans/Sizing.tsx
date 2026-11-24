import type { Size } from "./api";

export function Sizing({ size }: { size: Size }) {
  return <div className="plan-sizing">
    <strong>{size.quantity} shares / contracts</strong>
    <span>Planned risk ${size.planned_risk}</span><span>Entry value ${size.notional}</span>
    <p>{size.risk_description}. This is sizing, not permission to trade.</p>
  </div>;
}
