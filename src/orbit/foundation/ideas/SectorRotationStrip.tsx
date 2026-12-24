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

function CompactSectorStrip({
  rows,
  loading,
  selectedSymbol,
  onSelect,
}: {
  rows: readonly SectorRotationRow[];
  loading?: boolean;
  selectedSymbol?: string | null;
  onSelect?: (symbol: string | null) => void;
}) {
  const sorted = [...rows].sort((a, b) => {
    const aOk = a.rs_1w !== null && a.coverage !== "missing";
    const bOk = b.rs_1w !== null && b.coverage !== "missing";
    if (aOk !== bOk) return aOk ? -1 : 1;
    return (b.rs_1w ?? -999) - (a.rs_1w ?? -999);
  });
  const maxAbs = Math.max(0.5, ...sorted.map((r) => (r.rs_1w !== null ? Math.abs(r.rs_1w) : 0)));

  return (
    <section className="sector-compact-wrap" aria-label="Sector leadership 5D vs SPY" aria-busy={loading && !rows.length}>
      <div className="sector-compact-head">
        <h2>
          Sector leadership <span style={{ fontWeight: 400, color: "var(--ink2)" }}>· 5D vs SPY</span>
        </h2>
        <span>5-session return difference · pp</span>
      </div>
      {!rows.length ? <div className="sector-placeholder" role="status">
        {loading ? "Loading sectors…" : "Sector data unavailable"}
      </div> : <>
      <div className="sector-compact-grid" role="group" aria-label="Filter by sector ETF">
        {sorted.map((row) => {
          const val = row.coverage === "missing" ? null : row.rs_1w;
          const tone = val === null ? "flat" : val > 0 ? "up" : val < 0 ? "down" : "flat";
          const pctWidth = val === null ? 0 : Math.max(6, Math.round((Math.abs(val) / maxAbs) * 100));
          const active = selectedSymbol === row.symbol;
          const details = [
            `${row.name} (${row.symbol})`,
            row.session_date ? `Session ${row.session_date}` : null,
            row.rs_1m !== null ? `21D ${row.rs_1m >= 0 ? "+" : ""}${row.rs_1m.toFixed(1)} pp` : null,
            row.rs_3m !== null ? `63D ${row.rs_3m >= 0 ? "+" : ""}${row.rs_3m.toFixed(1)} pp` : null,
          ]
            .filter(Boolean)
            .join(" · ");
          return (
            <button
              key={row.symbol}
              type="button"
              className="sector-tile"
              data-tone={tone}
              aria-pressed={active}
              title={details}
              onClick={() => onSelect?.(active ? null : row.symbol)}
            >
              <span className="sector-tile-sym">{row.symbol}</span>
              <span className="sector-tile-val">
                {val === null ? "—" : `${val >= 0 ? "+" : ""}${val.toFixed(1)}`}
              </span>
              <span className="sector-tile-bar" aria-hidden="true">
                {val !== null && <span className="sector-tile-bar-fill" style={{ width: `${pctWidth}%` }} />}
              </span>
            </button>
          );
        })}
      </div>
      <div className="sector-compact-select-wrap">
        <label>
          <span>5D vs SPY</span>
          <select
            aria-label="Filter by sector"
            value={selectedSymbol ?? ""}
            onChange={(e) => onSelect?.(e.target.value || null)}
          >
            <option value="">All sectors</option>
            {sorted.map((row) => {
              const val = row.coverage === "missing" ? null : row.rs_1w;
              const suffix = val === null ? "—" : `${val >= 0 ? "+" : ""}${val.toFixed(1)} pp`;
              return (
                <option key={row.symbol} value={row.symbol}>
                  {row.symbol} · {row.name} ({suffix})
                </option>
              );
            })}
            <option value="ETF">ETFs / Funds</option>
            <option value="UNCLASSIFIED">Unclassified</option>
          </select>
        </label>
      </div>
      </>}
    </section>
  );
}

export function SectorRotationStrip(props: {
  mode?: "full" | "compact";
  highlightSector?: string | null;
  selectedSymbol?: string | null;
  onSelectSector?: (row: SectorRotationRow) => void;
  onSelect?: (symbol: string | null) => void;
  connectionId?: string | null;
  rows?: readonly SectorRotationRow[];
  loading?: boolean;
}) {
  if (props.rows) {
    if (props.mode === "compact") {
      return (
        <CompactSectorStrip
          rows={props.rows}
          loading={props.loading}
          selectedSymbol={props.selectedSymbol ?? props.highlightSector ?? null}
          onSelect={props.onSelect}
        />
      );
    }
    if (!props.rows.length) return null;
    return <FullSectorStrip data={props.rows} {...props} />;
  }
  return <FetchedSectorStrip {...props} />;
}

function FetchedSectorStrip(props: {
  mode?: "full" | "compact";
  highlightSector?: string | null;
  selectedSymbol?: string | null;
  onSelectSector?: (row: SectorRotationRow) => void;
  onSelect?: (symbol: string | null) => void;
  connectionId?: string | null;
}) {
  const query = useQuery({
    queryKey: ["sectors", "rotation-strip", props.connectionId ?? "disconnected"],
    queryFn: sectorRotationApi.strip,
    staleTime: 60_000,
    retry: false,
  });
  if (query.isPending) return <p role="status">Loading 11-sector rotation strip…</p>;
  if (query.error || !query.data?.length) return null;
  if (props.mode === "compact") {
    return (
      <CompactSectorStrip
        rows={query.data}
        selectedSymbol={props.selectedSymbol ?? props.highlightSector ?? null}
        onSelect={props.onSelect}
      />
    );
  }
  return <FullSectorStrip data={query.data} {...props} />;
}

function SectorPill({
  row,
  val,
  active,
  interactive,
  onClick,
}: {
  row: SectorRotationRow;
  val: number | null;
  active: boolean;
  interactive: boolean;
  onClick?: () => void;
}) {
  const tone = val === null ? "flat" : val > 0.25 ? "up" : val < -0.25 ? "down" : "flat";
  const label = val === null ? "—" : `${val >= 0 ? "+" : ""}${val.toFixed(1)} pp`;
  const title = `${row.name} (${row.symbol}) vs SPY`;
  const content = (
    <>
      <span className="sector-pill-sym">{row.symbol}</span>
      <small className="sector-pill-name">{row.name}</small>
      <strong className="sector-pill-val">{label}</strong>
    </>
  );
  if (interactive) {
    return (
      <button type="button" className="sector-pill" data-tone={tone} data-active={active || undefined} onClick={onClick} title={title}>
        {content}
      </button>
    );
  }
  return (
    <div className="sector-pill" data-tone={tone} data-active={active || undefined} title={title}>
      {content}
    </div>
  );
}

function FullSectorStrip({
  data,
  highlightSector,
  selectedSymbol,
  onSelectSector,
  onSelect,
}: {
  data: readonly SectorRotationRow[];
  highlightSector?: string | null;
  selectedSymbol?: string | null;
  onSelectSector?: (row: SectorRotationRow) => void;
  onSelect?: (symbol: string | null) => void;
}) {
  const [windowKey, setWindowKey] = useState<SectorRotationWindow>("1m");
  const interactive = Boolean(onSelect || onSelectSector);
  const sorted = [...data].sort((a, b) => (rsValue(b, windowKey) ?? -999) - (rsValue(a, windowKey) ?? -999));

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
          const active = (selectedSymbol ?? highlightSector) === row.symbol;
          return (
            <SectorPill
              key={row.symbol}
              row={row}
              val={rsValue(row, windowKey)}
              active={active}
              interactive={interactive}
              onClick={() => {
                onSelectSector?.(row);
                onSelect?.(active ? null : row.symbol);
              }}
            />
          );
        })}
      </div>
    </section>
  );
}
