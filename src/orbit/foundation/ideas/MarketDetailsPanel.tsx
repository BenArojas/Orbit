import { useLayoutEffect, useRef } from "react";
import { Button } from "@ui-sdk/react/button";
import { X } from "lucide-react";
import type { MarketAssessmentResponse, MarketInstrumentEvidence } from "@/modules/parallax/api";
import { valueText } from "./api";

export function MarketDetailsPanel({ id, market, onClose }: {
  id: string; market: MarketAssessmentResponse; onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const panel = dialog.current;
    if (!panel) return;
    const previous = document.activeElement;
    panel.show();
    const dismiss = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented) return;
      event.preventDefault();
      onClose();
    };
    panel.addEventListener("keydown", dismiss);
    return () => {
      panel.removeEventListener("keydown", dismiss);
      panel.close();
      if (previous instanceof HTMLElement && panel.contains(document.activeElement)) previous.focus();
      else if (previous instanceof HTMLElement && document.activeElement === document.body) previous.focus();
    };
  }, [onClose]);
  return <dialog className="market-details foundation-card" ref={dialog} id={id} aria-labelledby={`${id}-title`}>
    <header className="market-details-header">
      <div><h2 id={`${id}-title`}>How Orbit reads the market</h2>
        {market.evidence_session && <span>Completed session · {market.evidence_session}</span>}</div>
      <Button type="button" aria-label="Close market details" autoFocus onClick={onClose}><X size={18} aria-hidden="true" /></Button>
    </header>
    <div className="market-details-grid">
      <EvidenceTable title="Benchmark trend" rows={market.indices} />
      <EvidenceTable title="Sector breadth" rows={market.sectors} sector />
    </div>
    {market.issues.length > 0 && <ul className="market-details-issues">{market.issues.map((issue) => <li key={issue}>{issue}</li>)}</ul>}
  </dialog>;
}

function EvidenceTable({ title, rows, sector = false }: { title: string; rows: MarketInstrumentEvidence[]; sector?: boolean }) {
  return <table>
    <caption>{title}</caption>
    <thead><tr>
      <th scope="col">{sector ? "Sector" : "Symbol"}</th>
      {!sector && <th scope="col">Trend</th>}
      <th scope="col">Close</th>
      {!sector && <th scope="col">21-day EMA</th>}
      <th scope="col">50-day SMA</th>
      {sector && <th scope="col">At close</th>}
    </tr></thead>
    <tbody>{rows.map((row) => <EvidenceRow key={row.symbol} row={row} sector={sector} />)}</tbody>
  </table>;
}

function EvidenceRow({ row, sector }: { row: MarketInstrumentEvidence; sector: boolean }) {
  const position = row.above_sma50 == null ? "Unavailable" : row.above_sma50 ? "Above" : "Below";
  return <tr>
    <th scope="row" title={row.unavailable_reason ?? undefined}>{row.symbol}{sector && row.name && <small>{row.name}</small>}</th>
    {!sector && <td className="market-detail-trend">{row.trend ?? "Unavailable"}</td>}
    <td className="market-number">{valueText(row.close)}</td>
    {!sector && <td className="market-number">{valueText(row.ema21)}</td>}
    <td className="market-number">{valueText(row.sma50)}</td>
    {sector && <td data-position={row.above_sma50 == null ? undefined : String(row.above_sma50)}>{position}</td>}
  </tr>;
}
