import { useRef, useState } from "react";
import type { LiveOrbitTrade } from "./api";

export function StopRail({ trade, onTighten, onOpenWiden }: {
  trade: LiveOrbitTrade;
  onTighten: (newStop: string) => void;
  onOpenWiden: (prefillStop: string) => void;
}) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const [dragPrice, setDragPrice] = useState<number | null>(null);

  const stopVal = trade.current_stop ? Number(trade.current_stop) : null;
  const entryVal = trade.avg_entry ? Number(trade.avg_entry) : null;
  const nowVal = trade.current_price ? Number(trade.current_price) : null;
  const targetVals = trade.targets.map((t) => Number(t.price)).filter(Number.isFinite);

  const points = [stopVal, entryVal, nowVal, ...targetVals].filter((v): v is number => v != null && Number.isFinite(v));
  if (points.length === 0) {
    return <div className="live-rail"><p>Price rail waiting for entry or quote.</p></div>;
  }

  const rawMin = Math.min(...points);
  const rawMax = Math.max(...points);
  const pad = Math.max(0.25, (rawMax - rawMin) * 0.14);
  const min = rawMin - pad;
  const max = rawMax + pad;
  const span = Math.max(0.01, max - min);
  const toPct = (price: number) => Math.max(3, Math.min(97, ((price - min) / span) * 100));

  const tick = Math.max(0.0001, Number(trade.min_tick ?? "0.01") || 0.01);
  const tickDecimals = Math.max(2, (String(tick).split(".")[1] ?? "").length);
  const clientXToPrice = (clientX: number) => {
    const rect = svgRef.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0) return stopVal ?? rawMin;
    const ratio = Math.max(0.02, Math.min(0.98, (clientX - rect.left) / rect.width));
    const raw = min + ratio * span;
    return Number((Math.round(raw / tick) * tick).toFixed(tickDecimals));
  };

  const shownStop = dragPrice ?? stopVal;

  return <div className="live-rail" aria-label="Trade price rail">
    <svg ref={svgRef} viewBox="0 0 600 72" role="img" aria-label={`${trade.symbol} stop, entry, current price, and targets`}>
      <line x1="18" y1="36" x2="582" y2="36" stroke="var(--edge)" strokeWidth="4" strokeLinecap="round" />
      {shownStop != null && entryVal != null && (
        <line
          x1={toPct(Math.min(shownStop, entryVal)) * 6}
          y1="36"
          x2={toPct(Math.max(shownStop, entryVal)) * 6}
          y2="36"
          stroke={shownStop >= entryVal ? "var(--up)" : "var(--down)"}
          strokeWidth="4"
        />
      )}
      {entryVal != null && (
        <g transform={`translate(${toPct(entryVal) * 6}, 36)`}>
          <circle r="5" fill="var(--ink2)" />
          <text y="-14" textAnchor="middle" fill="var(--ink2)" fontSize="10">Entry</text>
        </g>
      )}
      {trade.targets.map((t) => {
        const val = Number(t.price);
        if (!Number.isFinite(val)) return null;
        return <g key={t.index} transform={`translate(${toPct(val) * 6}, 36)`}>
          <circle r="5" fill={t.filled ? "var(--ink3)" : "var(--up)"} />
          <text y="-14" textAnchor="middle" fill="var(--up)" fontSize="10">{`T${t.index + 1}`}</text>
        </g>;
      })}
      {nowVal != null && (
        <g transform={`translate(${toPct(nowVal) * 6}, 36)`}>
          <rect x="-3" y="-12" width="6" height="24" rx="2" fill="var(--c30)" />
        </g>
      )}
      {shownStop != null && (
        <g
          transform={`translate(${toPct(shownStop) * 6}, 36)`}
          style={{ cursor: trade.can_modify_stop ? "ew-resize" : "default" }}
          onPointerDown={(event) => {
            if (!trade.can_modify_stop || !event.nativeEvent.isTrusted) return;
            event.currentTarget.setPointerCapture(event.pointerId);
            setDragPrice(shownStop);
          }}
          onPointerMove={(event) => {
            if (dragPrice == null) return;
            setDragPrice(clientXToPrice(event.clientX));
          }}
          onPointerUp={(event) => {
            if (dragPrice == null || stopVal == null) return;
            const dropped = clientXToPrice(event.clientX);
            setDragPrice(null);
            if (dropped > stopVal + 0.005) onTighten(dropped.toFixed(2));
            else if (dropped < stopVal - 0.005) onOpenWiden(dropped.toFixed(2));
          }}
          onPointerCancel={() => setDragPrice(null)}
        >
          <circle r="8" fill={shownStop >= (entryVal ?? Infinity) ? "var(--up)" : "var(--down)"} />
          <text y="24" textAnchor="middle" fill="var(--ink)" fontSize="10" fontWeight="600">Stop</text>
        </g>
      )}
    </svg>
    <div className="live-rail-legend live-mono">
      {shownStop != null && <span>Stop ${shownStop.toFixed(2)}</span>}
      {entryVal != null && <span>Entry ${entryVal.toFixed(2)}</span>}
      {nowVal != null && <span>Now ${nowVal.toFixed(2)}</span>}
      {trade.targets.map((t) => <span key={t.index}>T{t.index + 1} ${t.price}{t.filled ? " (filled)" : ""}</span>)}
    </div>
    {trade.can_modify_stop && (
      <p>Drag the stop right to tighten immediately. Dragging left opens the inline widen check.</p>
    )}
  </div>;
}
