import { useEffect, useState } from "react";
import { Button } from "@ui-sdk/react/button";
import type { DiscoveryRow, DiscoveryState } from "@/types/ideasDiscovery";
import type { ScannerHygieneFilters, ScannerPresetId } from "@/types/marketScanner";
import { Picker } from "../components/Picker";
import type { Candidate } from "./api";
import { quoteDisplay } from "./domain/quoteDisplay";
import { scannerFilterLabel } from "./domain/scanCoverage";

const PRESET_LIST: { id: ScannerPresetId; label: string }[] = [
  { id: "top_gainers", label: "Top Gainers" },
  { id: "unusual_volume", label: "Unusual Volume" },
  { id: "gapping_up_3pct", label: "Gapping Up > 3%" },
  { id: "near_52w_highs", label: "Near 52W Highs" },
  { id: "high_option_activity", label: "High Option Activity" },
];

function fmtCompactDollar(value: number | null): string {
  if (value === null) return "—";
  if (value >= 1e9) return `$${(value / 1e9).toFixed(1)}B`;
  if (value >= 1e6) return `$${(value / 1e6).toFixed(1)}M`;
  return `$${value.toLocaleString()}`;
}

function ScannerNumberField({ label, min, step, value, onChange }: {
  label: string; min: number; step: number; value: number; onChange: (value: number) => void;
}) {
  return (
    <label className="scanner-field">
      <span>{label}</span>
      <input
        type="number"
        min={min}
        step={step}
        value={value}
        onChange={(event) => onChange(Number(event.target.value))}
      />
    </label>
  );
}

function ScannerRowItem({
  row,
  connected,
  open,
}: {
  row: DiscoveryRow;
  connected: boolean;
  open: (candidate: Candidate, compare?: boolean) => void;
}) {
  const { last: livePrice, label } = quoteDisplay(row.price, connected);
  const adv20 = row.evidence?.avg_dollar_volume_20d ?? null;
  const sessDv = row.evidence?.session_dollar_volume ?? null;
  const rangePct = row.evidence?.range_pct ?? null;
  const filterTag = scannerFilterLabel(row.evidence);

  return (
    <article className="setup-row" aria-label={row.candidate.symbol}>
      <button type="button" className="setup-ticker" onClick={() => open(row.asCandidate)}>
        {row.candidate.symbol} <span aria-hidden="true">↗</span>
      </button>
      <div className="setup-reason">
        <strong>
          {livePrice !== null ? `$${livePrice.toFixed(2)}` : label}
          {livePrice !== null && label && ` · ${label}`}
          {livePrice !== null && row.dayChangePct !== null
            ? ` · ${row.dayChangePct >= 0 ? "+" : ""}${row.dayChangePct.toFixed(2)}%`
            : ""}
        </strong>
        <span>
          {row.candidate.name ?? `Rank #${row.candidate.providerRank ?? "—"}`}
          {adv20 !== null ? ` · 20D Avg $Vol ${fmtCompactDollar(adv20)}` : ""}
          {adv20 === null && sessDv !== null ? ` · Session $Vol ${fmtCompactDollar(sessDv)}` : ""}
          {rangePct !== null ? ` · Range ${rangePct.toFixed(1)}%` : ""}
          {` · ${filterTag}`}
        </span>
      </div>
      <div className="setup-actions">
        <Button onClick={() => open(row.asCandidate, true)}>Compare</Button>
        <Button onClick={() => open(row.asCandidate)}>Chart</Button>
      </div>
    </article>
  );
}

export function LiveScanner({
  discovery,
  open,
}: {
  discovery: DiscoveryState;
  open: (candidate: Candidate, compare?: boolean) => void;
}) {
  const [draftPreset, setDraftPreset] = useState<ScannerPresetId>(discovery.filters.preset);
  const [draftHygiene, setDraftHygiene] = useState<ScannerHygieneFilters>(discovery.filters.hygiene);

  useEffect(() => {
    setDraftPreset(discovery.filters.preset);
    setDraftHygiene(discovery.filters.hygiene);
  }, [discovery.filters.preset, discovery.filters.hygiene]);

  const dirty =
    draftPreset !== discovery.filters.preset ||
    JSON.stringify(draftHygiene) !== JSON.stringify(discovery.filters.hygiene);

  const { scanner } = discovery;
  const applyLocal = () => {
    discovery.applyFilters({ preset: draftPreset, hygiene: draftHygiene });
  };

  return (
    <section className="foundation-card setup-scan live-scanner" aria-label="Whole-market live scanner">
      <div className="setup-scan-header">
        <div>
          <h2>Whole-Market Live Scanner</h2>
          <p role="status">
            IBKR preset · Every 20 seconds · {!discovery.board && discovery.connected && !discovery.boardError
              ? "Loading broker rows…"
              : scanner.count && !scanner.checked && discovery.connected && !discovery.paused
                ? `${scanner.count} broker rows · Awaiting evidence`
                : `${scanner.count} broker rows · ${scanner.checked} checked`}
          </p>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          {dirty && (
            <Button className="discovery-open-chart" onClick={applyLocal}>
              Apply filters
            </Button>
          )}
          <Button disabled={!discovery.connected} onClick={discovery.retry}>
            Refresh scan
          </Button>
        </div>
      </div>

      <div className="scanner-presets" role="group" aria-label="Scanner presets">
        {PRESET_LIST.map((item) => (
          <Button
            key={item.id}
            aria-pressed={draftPreset === item.id}
            onClick={() => {
              setDraftPreset(item.id);
              discovery.applyFilters({ preset: item.id, hygiene: draftHygiene });
            }}
          >
            {item.label}
          </Button>
        ))}
      </div>

      <div className="scanner-hygiene" aria-label="Liquidity hygiene filters">
        <ScannerNumberField
          label="Min price ($)"
          min={1}
          step={1}
          value={draftHygiene.min_price}
          onChange={(value) => setDraftHygiene({ ...draftHygiene, min_price: Math.max(0.5, value || 0.5) })}
        />
        <ScannerNumberField
          label="Min 20D avg $ vol ($M)"
          min={0}
          step={1}
          value={Math.round(draftHygiene.min_avg_dollar_volume / 1_000_000)}
          onChange={(value) =>
            setDraftHygiene({ ...draftHygiene, min_avg_dollar_volume: Math.max(0, (value || 0) * 1_000_000) })
          }
        />
        <ScannerNumberField
          label="Min daily range (%)"
          min={0}
          step={0.5}
          value={draftHygiene.min_daily_swing_pct}
          onChange={(value) => setDraftHygiene({ ...draftHygiene, min_daily_swing_pct: Math.max(0, value || 0) })}
        />
        <Picker
          label="Rows"
          accessibleLabel="Scanner row limit"
          value={String(draftHygiene.limit)}
          groups={[{ items: [{ value: "25", label: "Top 25" }, { value: "50", label: "Top 50" }] }]}
          onChange={(v) => setDraftHygiene({ ...draftHygiene, limit: Number(v) })}
        />
      </div>

      {!discovery.connected && <p role="status">Connect to TWS / IB Gateway to stream live whole-market scans.</p>}
      {discovery.boardError && <p role="alert">{discovery.boardError}</p>}
      {discovery.board?.note && <p role="status">{discovery.board.note}</p>}
      {discovery.connected && discovery.board && scanner.count === 0 && !discovery.boardError && (
        <p role="status">No US stocks returned for the current preset.</p>
      )}
      {scanner.count > 0 && (
        <div className="setup-results">
          <div className="setup-heading" aria-hidden="true">
            <span>Ticker</span>
            <span>Live scan snapshot</span>
            <span>Actions</span>
          </div>
          {scanner.rows.map((row) => (
            <ScannerRowItem key={row.candidate.conid} row={row} connected={discovery.connected} open={open} />
          ))}
          {scanner.pages > 1 && (
            <div className="discovery-footer">
              <Button disabled={!scanner.page} onClick={() => scanner.setPage(scanner.page - 1)}>Previous</Button>
              <span>{scanner.page + 1} / {scanner.pages}</span>
              <Button disabled={scanner.page + 1 >= scanner.pages} onClick={() => scanner.setPage(scanner.page + 1)}>Next</Button>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
