import { useState } from "react";
import { Button } from "@ui-sdk/react/button";
import type { SliceStat } from "@/types/review";

const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const pct = new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 1 });

type SliceTab = "discipline" | "posture" | "time";

function SliceTable({ rows, label }: { rows: readonly SliceStat[]; label: string }) {
  if (!rows.length) return <p className="review-note">No verified closed trades in this breakdown yet.</p>;
  return <table className="review-table" aria-label={label}>
    <thead>
      <tr>
        <th scope="col">Segment</th>
        <th scope="col">Trades</th>
        <th scope="col">Win rate</th>
        <th scope="col">Avg R</th>
        <th scope="col">Net USD</th>
      </tr>
    </thead>
    <tbody>
      {rows.map((row) => <tr key={row.key}>
        <th scope="row">{row.label}</th>
        <td className="review-number">{row.trades}</td>
        <td className="review-number">{pct.format(Number(row.win_rate))}</td>
        <td className="review-number">{row.average_r !== null ? `${row.average_r} R` : "—"}</td>
        <td className="review-number">{usd.format(Number(row.net_realized_usd))}</td>
      </tr>)}
    </tbody>
  </table>;
}

export function PerformanceSlices({
  discipline,
  byPosture,
  byTimeOfDay,
}: {
  discipline: readonly SliceStat[];
  byPosture: readonly SliceStat[];
  byTimeOfDay: readonly SliceStat[];
}) {
  const [tab, setTab] = useState<SliceTab>("discipline");
  const activeRows = tab === "discipline" ? discipline : tab === "posture" ? byPosture : byTimeOfDay;
  const activeLabel = tab === "discipline" ? "Discipline vs. edge breakdown" : tab === "posture" ? "Market posture breakdown" : "Time of day breakdown";

  return <section className="foundation-card review-sheet" aria-label="Performance breakdowns">
    <header className="review-sheet-header">
      <h2>Discipline &amp; context slices</h2>
      <div className="review-toolbar" role="tablist" aria-label="Breakdown slices">
        <Button type="button" role="tab" aria-selected={tab === "discipline"} onClick={() => setTab("discipline")}>Discipline vs. Edge</Button>
        <Button type="button" role="tab" aria-selected={tab === "posture"} onClick={() => setTab("posture")}>Market Posture</Button>
        <Button type="button" role="tab" aria-selected={tab === "time"} onClick={() => setTab("time")}>Time of Day</Button>
      </div>
    </header>
    <SliceTable rows={activeRows} label={activeLabel} />
  </section>;
}
