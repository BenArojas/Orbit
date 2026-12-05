import { useEffect, useLayoutEffect, useRef } from "react";
import {
  CandlestickSeries, ColorType, createChart, createSeriesMarkers,
  type SeriesMarker, type Time, type UTCTimestamp,
} from "lightweight-charts";
import { X } from "lucide-react";
import { Button } from "@ui-sdk/react/button";
import type { ReplayMarker, TradeReplayResponse } from "@/types/review";
import { activityTime } from "../reviewActivity";
import { useTradeReplay } from "../useReview";

function toChartMarker(m: ReplayMarker): SeriesMarker<Time> | null {
  if (m.time === null) return null;
  const isEntry = m.kind === "entry";
  const isStop = m.kind === "stop_move";
  return {
    time: m.time as UTCTimestamp,
    position: isEntry || isStop ? "belowBar" : "aboveBar",
    color: isEntry ? "#2563eb" : isStop ? "#d97706" : m.kind === "target" ? "#16a34a" : "#dc2626",
    shape: isEntry ? "arrowUp" : isStop ? "circle" : "arrowDown",
    text: m.label,
  };
}

function mountReplayChart(node: HTMLDivElement, data: TradeReplayResponse) {
  const css = getComputedStyle(node);
  const chart = createChart(node, {
    width: node.clientWidth || 640, height: 300,
    layout: {
      background: { type: ColorType.Solid, color: css.getPropertyValue("--card").trim() || "#111" },
      textColor: css.getPropertyValue("--ink2").trim() || "#ccc", attributionLogo: false,
    },
    grid: { vertLines: { visible: false }, horzLines: { color: css.getPropertyValue("--edge").trim() || "#333" } },
    timeScale: { borderVisible: false },
  });
  const series = chart.addSeries(CandlestickSeries, { borderVisible: false });
  series.setData(data.candles.map((c) => ({ ...c, time: c.time as UTCTimestamp })));
  const markers = data.markers.map(toChartMarker).filter((m): m is SeriesMarker<Time> => m !== null);
  if (markers.length) createSeriesMarkers(series, markers);
  for (const lvl of data.levels) {
    series.createPriceLine({
      price: lvl.price, color: lvl.kind === "entry" ? "#2563eb" : lvl.kind === "target" ? "#16a34a" : "#d97706",
      lineWidth: 1, lineStyle: lvl.kind === "entry" ? 0 : 2, axisLabelVisible: true, title: lvl.label,
    });
  }
  chart.timeScale().fitContent();
  return () => { chart.remove(); };
}

function ReplayChartCanvas({ data }: { data: TradeReplayResponse }) {
  const host = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (!host.current || !data.bars_available || !data.candles.length) return;
    return mountReplayChart(host.current, data);
  }, [data]);
  if (!data.bars_available) {
    return <p className="review-note">No cached daily bars available in SQLite for this trade window. Marker timeline and planned levels are shown below.</p>;
  }
  return <div ref={host} className="review-replay-canvas" aria-label={`Trade replay chart for ${data.symbol ?? data.conid}`} />;
}

export function TradeReplayDialog({ planId, onClose }: { planId: string | null; onClose: () => void }) {
  const { data, isPending, isError } = useTradeReplay(planId);
  useEffect(() => {
    if (!planId) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [planId, onClose]);
  if (!planId) return null;

  return <div className="review-replay-backdrop" role="dialog" aria-modal="true" aria-label="Trade replay on chart" data-agent-hidden="">
    <div className="foundation-card review-replay-modal">
      <header className="review-sheet-header">
        <div>
          <h2>Trade replay · {data?.symbol ?? planId}</h2>
          <span>Local cached bars &amp; broker execution markers (zero broker calls)</span>
        </div>
        <Button type="button" aria-label="Close trade replay" onClick={onClose}><X size={16} aria-hidden="true" /></Button>
      </header>
      {isPending && <p className="review-note" role="status">Loading replay…</p>}
      {isError && <p className="review-note" role="alert">Trade replay unavailable.</p>}
      {data && <>
        <ReplayChartCanvas data={data} />
        <ul className="review-replay-markers" aria-label="Replay markers">
          {data.markers.map((m) => <li key={m.id}>
            <strong>{m.label}</strong>
            {m.at && <time dateTime={m.at}> · {activityTime(m.at, true)} ET</time>}
            {m.detail && <span> — {m.detail}</span>}
          </li>)}
        </ul>
      </>}
    </div>
  </div>;
}
