import type { LiveOrbitTrade } from "./api";

export function stopRailScale(trade: LiveOrbitTrade) {
  const stopVal = trade.current_stop ? Number(trade.current_stop) : null;
  const entryVal = trade.avg_entry ? Number(trade.avg_entry) : null;
  const nowVal = trade.current_price ? Number(trade.current_price) : null;
  const targetVals = trade.targets.map((t) => Number(t.price)).filter(Number.isFinite);

  const points = [stopVal, entryVal, nowVal, ...targetVals].filter((v): v is number => v != null && Number.isFinite(v));
  if (points.length === 0) {
    return null;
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
  return { stopVal, entryVal, nowVal, rawMin, min, span, toPct, tick, tickDecimals };
}
