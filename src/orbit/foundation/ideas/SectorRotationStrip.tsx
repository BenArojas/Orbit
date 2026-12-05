import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { sectorRotationApi } from "@/services/sectorRotationApi";
import type { SectorRotationRow, SectorRotationWindow } from "@/types/sectorRotation";

const WINDOWS: { id: SectorRotationWindow; label: string }[] = [
  { id: "intraday", label: "Intraday RS" },
  { id: "1w", label: "1W" },
  { id: "1m", label: "1M" },
  { id: "3m", label: "3M" },
];

function rsValue(row: SectorRotationRow, win: SectorRotationWindow): number | null {
  if (win === "1w") return row.rs_1w;
  if (win === "1m") return row.rs_1m;
  if (win === "3m") return row.rs_3m;
  return row.rs_intraday;
}

export function SectorRotationStrip({
  highlightSector,
  onSelectSector,
}: {
  highlightSector?: string | null;
  onSelectSector?: (row: SectorRotationRow) => void;
}) {
  const [windowKey, setWindowKey] = useState<SectorRotationWindow>("1m");
  const query = useQuery({
    queryKey: ["sectors", "rotation-strip"],
    queryFn: sectorRotationApi.strip,
    staleTime: 60_000,
    retry: false,
  });

  if (query.isPending) return <p role="status">Loading 11-sector rotation strip…</p>;
  if (query.error || !query.data?.length) return null;

  const sorted = [...query.data].sort((a, b) => (rsValue(b, windowKey) ?? -999) - (rsValue(a, windowKey) ?? -999));

  return (
    <section className="foundation-card sector-rotation-strip" aria-label="11-sector rotation strip">
      <div className="sector-strip-head">
        <strong>11-Sector Rotation vs SPY</strong>
        <div className="compare-seg" role="group" aria-label="Sector rotation window">
          {WINDOWS.map((w) => (
            <Button key={w.id} aria-pressed={windowKey === w.id} onClick={() => setWindowKey(w.id)}>
              {w.label}
            </Button>
          ))}
        </div>
      </div>
      <div className="sector-strip-grid">
        {sorted.map((row) => {
          const val = rsValue(row, windowKey);
          const tone = val === null ? "flat" : val > 0.25 ? "up" : val < -0.25 ? "down" : "flat";
          const active = highlightSector === row.symbol;
          return (
            <button
              key={row.symbol}
              type="button"
              className="sector-pill"
              data-tone={tone}
              data-active={active || undefined}
              onClick={() => onSelectSector?.(row)}
              title={`${row.name} (${row.symbol}) vs SPY`}
            >
              <span>{row.symbol}</span>
              <small>{row.name}</small>
              <strong>{val === null ? "—" : `${val >= 0 ? "+" : ""}${val.toFixed(1)}%`}</strong>
            </button>
          );
        })}
      </div>
    </section>
  );
}
