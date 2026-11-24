import { useRef, useState, type Dispatch, type SetStateAction } from "react";
import { stopRailScale } from "./stopRailScale";
import type { LiveOrbitTrade } from "./api";

export function StopRail({ trade, onTighten, onOpenWiden }: {
  trade: LiveOrbitTrade;
  onTighten: (newStop: string) => void;
  onOpenWiden: (prefillStop: string) => void;
}) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const [dragPrice, setDragPrice] = useState<number | null>(null);

  const scale = stopRailScale(trade);
  if (!scale) return <div className="live-rail"><p>Price rail waiting for entry or quote.</p></div>;
  const { stopVal, entryVal, nowVal, rawMin, min, span, toPct, tick, tickDecimals } = scale;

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
      <RailRiskSpan shownStop={shownStop} entryVal={entryVal} toPct={toPct} />
      <RailMarkers trade={trade} entryVal={entryVal} nowVal={nowVal} toPct={toPct} />
      <StopHandle trade={trade} shownStop={shownStop} entryVal={entryVal} stopVal={stopVal} dragPrice={dragPrice} setDragPrice={setDragPrice} clientXToPrice={clientXToPrice} toPct={toPct} onTighten={onTighten} onOpenWiden={onOpenWiden} />
    </svg>
    <RailLegend trade={trade} shownStop={shownStop} entryVal={entryVal} nowVal={nowVal} />
    {trade.can_modify_stop && (
      <p>Drag the stop right to tighten immediately. Dragging left opens the inline widen check.</p>
    )}
  </div>;
}

function RailRiskSpan({ shownStop, entryVal, toPct }: { shownStop: number | null; entryVal: number | null; toPct: (price: number) => number }) {
  return <>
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
  </>;
}

function RailMarkers({ trade, entryVal, nowVal, toPct }: { trade: LiveOrbitTrade; entryVal: number | null; nowVal: number | null; toPct: (price: number) => number }) {
  return <>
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
  </>;
}

function StopHandle({ trade, shownStop, entryVal, stopVal, dragPrice, setDragPrice, clientXToPrice, toPct, onTighten, onOpenWiden }: { trade: LiveOrbitTrade; shownStop: number | null; entryVal: number | null; stopVal: number | null; dragPrice: number | null; setDragPrice: Dispatch<SetStateAction<number | null>>; clientXToPrice: (x: number) => number; toPct: (price: number) => number; onTighten: (stop: string) => void; onOpenWiden: (stop: string) => void }) {
  return <>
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
  </>;
}

function RailLegend({ trade, shownStop, entryVal, nowVal }: { trade: LiveOrbitTrade; shownStop: number | null; entryVal: number | null; nowVal: number | null }) {
  return <div className="live-rail-legend live-mono">
      {shownStop != null && <span>Stop ${shownStop.toFixed(2)}</span>}
      {entryVal != null && <span>Entry ${entryVal.toFixed(2)}</span>}
      {nowVal != null && <span>Now ${nowVal.toFixed(2)}</span>}
      {trade.targets.map((t) => <span key={t.index}>T{t.index + 1} ${t.price}{t.filled ? " (filled)" : ""}</span>)}
    </div>;
}
