import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { marketScannerApi } from "@/services/marketScannerApi";
import type { ScannerHygieneFilters, ScannerPresetId, ScannerRow } from "@/types/marketScanner";
import { CatalystBadge } from "../components/CatalystBadge";
import { Picker } from "../components/Picker";
import { errorText, type Candidate } from "./api";

const PRESET_LIST: { id: ScannerPresetId; label: string }[] = [
  { id: "top_gainers", label: "Top Gainers" },
  { id: "unusual_volume", label: "Unusual Volume" },
  { id: "gapping_up_3pct", label: "Gapping Up > 3%" },
  { id: "near_52w_highs", label: "Near 52W Highs" },
  { id: "high_option_activity", label: "High Option Activity" },
];

const DEFAULT_FILTERS: ScannerHygieneFilters = {
  min_price: 5,
  min_avg_dollar_volume: 5_000_000,
  min_daily_swing_pct: 1.5,
  limit: 25,
};

function fmtCompactDollar(value: number | null): string {
  if (value === null) return "—";
  if (value >= 1e9) return `$${(value / 1e9).toFixed(1)}B`;
  if (value >= 1e6) return `$${(value / 1e6).toFixed(1)}M`;
  return `$${value.toLocaleString()}`;
}

function ScannerNumberField({ label, min, step, value, onChange }: {
  label: string; min: number; step: number; value: number; onChange: (value: number) => void;
}) {
  return <label className="scanner-field"><span>{label}</span>
    <input type="number" min={min} step={step} value={value}
      onChange={(event) => onChange(Number(event.target.value))} />
  </label>;
}

function ScannerPresetBar({ preset, onChange }: {
  preset: ScannerPresetId; onChange: (preset: ScannerPresetId) => void;
}) {
  return <div className="scanner-presets" role="group" aria-label="Scanner presets">
    {PRESET_LIST.map((item) => <Button key={item.id} aria-pressed={preset === item.id} onClick={() => onChange(item.id)}>
      {item.label}
    </Button>)}
  </div>;
}

function ScannerResults({ items, open }: { items: ScannerRow[]; open: (candidate: Candidate, compare?: boolean) => void }) {
  if (!items.length) return null;
  return <div className="setup-results">
    <div className="setup-heading" aria-hidden="true"><span>Ticker</span><span>Live scan snapshot</span><span>Actions</span></div>
    {items.map((row) => <ScannerResultRow key={row.conid} row={row} open={open} />)}
  </div>;
}

function ScannerFiltersBar({
  filters,
  onChange,
}: {
  filters: ScannerHygieneFilters;
  onChange: (next: ScannerHygieneFilters) => void;
}) {
  return (
    <div className="scanner-hygiene" aria-label="Liquidity hygiene filters">
      <ScannerNumberField label="Min price ($)" min={1} step={1} value={filters.min_price}
        onChange={(value) => onChange({ ...filters, min_price: Math.max(0.5, value || 0.5) })} />
      <ScannerNumberField label="Min avg $ vol ($M)" min={0} step={1} value={Math.round(filters.min_avg_dollar_volume / 1_000_000)}
        onChange={(value) => onChange({ ...filters, min_avg_dollar_volume: Math.max(0, (value || 0) * 1_000_000) })} />
      <ScannerNumberField label="Min daily swing (%)" min={0} step={0.5} value={filters.min_daily_swing_pct}
        onChange={(value) => onChange({ ...filters, min_daily_swing_pct: Math.max(0, value || 0) })} />
      <Picker
        label="Rows"
        accessibleLabel="Scanner row limit"
        value={String(filters.limit)}
        groups={[{ items: [{ value: "25", label: "Top 25" }, { value: "50", label: "Top 50" }] }]}
        onChange={(v) => onChange({ ...filters, limit: Number(v) })}
      />
    </div>
  );
}

function ScannerResultRow({
  row,
  open,
}: {
  row: ScannerRow;
  open: (candidate: Candidate, compare?: boolean) => void;
}) {
  const candidate: Candidate = {
    conid: row.conid,
    symbol: row.symbol,
    name: row.company_name,
    lists: [],
    leader: false,
  };
  return (
    <article className="setup-row" aria-label={row.symbol}>
      <button type="button" className="setup-ticker" onClick={() => open(candidate)}>
        {row.symbol} <span aria-hidden="true">↗</span>
      </button>
      <div className="setup-reason">
        <strong>
          {row.last_price !== null ? `$${row.last_price.toFixed(2)}` : "Price pending"}
          {row.change_pct !== null ? ` · ${row.change_pct >= 0 ? "+" : ""}${row.change_pct.toFixed(2)}%` : ""}
        </strong>
        <span>
          {row.company_name ?? `Rank #${row.rank}`}
          {row.avg_dollar_volume !== null ? ` · $Vol ${fmtCompactDollar(row.avg_dollar_volume)}` : ""}
          {row.daily_swing_pct !== null ? ` · Swing ${row.daily_swing_pct.toFixed(1)}%` : ""}
        </span>
        <CatalystBadge conid={row.conid} symbol={row.symbol} compact />
      </div>
      <div className="setup-actions">
        <Button onClick={() => open(candidate, true)}>Compare</Button>
        <Button onClick={() => open(candidate)}>Chart</Button>
      </div>
    </article>
  );
}

function ScannerHeader({ connected, fetching, onRefresh }: {
  connected: boolean; fetching: boolean; onRefresh: () => void;
}) {
  return <div className="setup-scan-header"><div>
    <h2>Whole-Market Live Scanner</h2>
    <p role="status">Streams top 25–50 US stocks from IBKR with liquidity hygiene filters.</p>
  </div><Button disabled={!connected || fetching} onClick={onRefresh}>{fetching ? "Scanning…" : "Refresh scan"}</Button></div>;
}

export function LiveScanner({
  open,
  connected,
}: {
  open: (candidate: Candidate, compare?: boolean) => void;
  connected: boolean;
}) {
  const [preset, setPreset] = useState<ScannerPresetId>("top_gainers");
  const [filters, setFilters] = useState<ScannerHygieneFilters>(DEFAULT_FILTERS);
  const scan = useQuery({
    queryKey: ["scanner", "run", preset, filters],
    queryFn: () => marketScannerApi.run(preset, filters, false),
    enabled: connected,
    staleTime: 15_000,
    retry: false,
  });

  return (
    <section className="foundation-card setup-scan" aria-label="Whole-market live scanner">
      <ScannerHeader connected={connected} fetching={scan.isFetching} onRefresh={() => void scan.refetch()} />

      <ScannerPresetBar preset={preset} onChange={setPreset} />

      <ScannerFiltersBar filters={filters} onChange={setFilters} />

      {!connected && <p role="status">Connect to TWS / IB Gateway to stream live whole-market scans.</p>}
      {scan.error && <p role="alert">{errorText(scan.error)}</p>}
      {scan.data?.note && <p role="status">{scan.data.note}</p>}
      {scan.data && scan.data.items.length === 0 && !scan.data.note && (
        <p role="status">No US stocks matched the current preset and liquidity filters.</p>
      )}
      {scan.data && <ScannerResults items={scan.data.items} open={open} />}
    </section>
  );
}
