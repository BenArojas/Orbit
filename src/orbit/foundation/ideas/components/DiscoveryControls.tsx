import { useState } from "react";
import { Button } from "@ui-sdk/react/button";
import { SlidersHorizontal } from "lucide-react";
import type { DiscoveryControlsProps, DiscoverySourceFilter } from "@/types/ideasDiscovery";
import type { ScannerHygieneFilters, ScannerPresetId } from "@/types/marketScanner";
import { playbookNames, type PlaybookId } from "../api";
import { setupPlaybookOrder } from "../setupResults";
import { DEFAULT_DISCOVERY_FILTERS } from "../useIdeasDiscovery";

const PRESET_LABELS: Record<ScannerPresetId, string> = {
  top_gainers: "Top gainers",
  unusual_volume: "Unusual volume",
  gapping_up_3pct: "Gapping up > 3%",
  near_52w_highs: "Near 52W highs",
  high_option_activity: "High option activity",
};

const SOURCE_LABELS: Record<DiscoverySourceFilter, string> = {
  all: "All sources",
  broker: "Broker scanner",
  leaders: "Published leaders",
  watchlists: "Watchlists",
};

const FEED_LABELS: Record<DiscoveryControlsProps["discovery"]["feedStatus"], string> = {
  rescanning: "Rescanning",
  paused: "Paused",
  partial: "Partial",
  stale: "Stale",
  unavailable: "Unavailable",
  offline: "Offline",
};

const etClock = new Intl.DateTimeFormat("en-US", {
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
  timeZone: "America/New_York",
});

function formatEtTime(iso: string | null): string {
  if (!iso) return "—";
  const ms = Date.parse(iso);
  return Number.isFinite(ms) ? `${etClock.format(ms)} ET` : "—";
}

function FiltersPanel({
  discovery,
  onClose,
}: {
  discovery: DiscoveryControlsProps["discovery"];
  onClose: () => void;
}) {
  const [preset, setPreset] = useState<ScannerPresetId>(discovery.filters.preset);
  const [source, setSource] = useState<DiscoverySourceFilter>(discovery.filters.source);
  const [playbook, setPlaybook] = useState<PlaybookId | "all">(discovery.filters.playbook);
  const [hygiene, setHygiene] = useState<ScannerHygieneFilters>(discovery.filters.hygiene);

  const handleApply = () => {
    discovery.applyFilters({ preset, source, playbook, hygiene });
    onClose();
  };

  const handleReset = () => {
    setPreset(DEFAULT_DISCOVERY_FILTERS.preset);
    setSource(DEFAULT_DISCOVERY_FILTERS.source);
    setPlaybook(DEFAULT_DISCOVERY_FILTERS.playbook);
    setHygiene(DEFAULT_DISCOVERY_FILTERS.hygiene);
    discovery.applyFilters(DEFAULT_DISCOVERY_FILTERS);
    onClose();
  };

  return (
    <section className="discovery-filters-popover" aria-label="Scanner filters">
      <div className="discovery-filters-grid">
        <label>
          Broker preset
          <select value={preset} onChange={(e) => setPreset(e.target.value as ScannerPresetId)}>
            {(Object.keys(PRESET_LABELS) as ScannerPresetId[]).map((id) => (
              <option key={id} value={id}>{PRESET_LABELS[id]}</option>
            ))}
          </select>
        </label>
        <label>
          Source
          <select value={source} onChange={(e) => setSource(e.target.value as DiscoverySourceFilter)}>
            {(Object.keys(SOURCE_LABELS) as DiscoverySourceFilter[]).map((id) => (
              <option key={id} value={id}>{SOURCE_LABELS[id]}</option>
            ))}
          </select>
        </label>
        <label>
          Playbook
          <select value={playbook} onChange={(e) => setPlaybook(e.target.value as PlaybookId | "all")}>
            <option value="all">All active playbooks</option>
            {setupPlaybookOrder.map((id) => (
              <option key={id} value={id}>{playbookNames[id]}</option>
            ))}
          </select>
        </label>
        <label>
          Min price ($)
          <input
            type="number"
            min={0.5}
            step={1}
            value={hygiene.min_price}
            onChange={(e) => setHygiene({ ...hygiene, min_price: Math.max(0.5, Number(e.target.value) || 0.5) })}
          />
        </label>
        <label>
          Min 20D avg $ vol ($M)
          <input
            type="number"
            min={0}
            step={1}
            value={Math.round(hygiene.min_avg_dollar_volume / 1_000_000)}
            onChange={(e) => setHygiene({ ...hygiene, min_avg_dollar_volume: Math.max(0, (Number(e.target.value) || 0) * 1_000_000) })}
          />
        </label>
        <label>
          Min daily range (%)
          <input
            type="number"
            min={0}
            step={0.5}
            value={hygiene.min_daily_swing_pct}
            onChange={(e) => setHygiene({ ...hygiene, min_daily_swing_pct: Math.max(0, Number(e.target.value) || 0) })}
          />
        </label>
      </div>
      <div className="discovery-filters-actions">
        <Button type="button" onClick={handleReset}>Reset defaults</Button>
        <Button type="button" onClick={onClose}>Cancel</Button>
        <Button type="button" className="discovery-open-chart" onClick={handleApply}>Apply</Button>
      </div>
    </section>
  );
}

export function DiscoveryControls({ discovery, variant }: DiscoveryControlsProps) {
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [detailsOpen, setDetailsOpen] = useState(false);

  if (variant === "header") {
    return (
      <>
        <div className="ideas-heading-controls">
          <span className="discovery-feed-pill" data-status={discovery.feedStatus}>
            <span className="discovery-feed-dot" aria-hidden="true" />
            <strong>{FEED_LABELS[discovery.feedStatus]}</strong>
            <span className="discovery-feed-clock">{formatEtTime(discovery.sourceAsOf)}</span>
          </span>
          <Button
            type="button"
            className="discovery-control-btn"
            onClick={() => discovery.setPaused(!discovery.paused)}
            disabled={!discovery.connected && !discovery.paused}
          >
            {discovery.paused ? "Resume" : "Pause"}
          </Button>
          <Button
            type="button"
            className="discovery-control-btn"
            aria-expanded={filtersOpen}
            onClick={() => setFiltersOpen((o) => !o)}
          >
            <SlidersHorizontal size={14} aria-hidden="true" /> Filters
          </Button>
        </div>
        {filtersOpen && <FiltersPanel discovery={discovery} onClose={() => setFiltersOpen(false)} />}
      </>
    );
  }

  if (variant === "banner") {
    if (!discovery.connected) {
      return (
        <div className="discovery-banner" role="status">
          <p>Disconnected. Last scan shown for reference. Live values are hidden.</p>
        </div>
      );
    }
    if (discovery.feedStatus === "unavailable" || discovery.feedStatus === "stale") {
      return (
        <div className="discovery-banner" role="status">
          <p>{discovery.boardError ?? "Scanner roster is stale. Showing the last same-connection scan."}</p>
          <Button type="button" onClick={discovery.retry}>Retry</Button>
        </div>
      );
    }
    const { failed, deferred, ineligible } = discovery.coverage;
    if (failed || deferred || ineligible) {
      return <div className="discovery-banner" role="status">
        <p>{[
          deferred && `${deferred} waiting for broker request capacity`,
          failed && `${failed} failed ${failed === 1 ? "check" : "checks"} scheduled for retry`,
          ineligible && `${ineligible} outside the current scan universe`,
        ].filter(Boolean).join(" · ")}</p>
      </div>;
    }
    if (discovery.sectorSummary.missingNames.length > 0 || discovery.coverage.missing > 0) {
      const missingSector = discovery.sectorSummary.missingNames[0];
      const msg = missingSector
        ? `${missingSector} data incomplete. Unverified rows are outside Matches.`
        : `Incomplete evidence for ${discovery.coverage.missing} ${discovery.coverage.missing === 1 ? "candidate" : "candidates"}.`;
      return (
        <div className="discovery-banner" role="status">
          <p>{msg}</p>
        </div>
      );
    }
    return null;
  }

  const cov = discovery.coverage;
  return (
    <div>
      <div className="discovery-footer">
        <button
          type="button"
          className="discovery-details-toggle"
          aria-expanded={detailsOpen}
          onClick={() => setDetailsOpen((o) => !o)}
        >
          Scan details
        </button>
        <span>
          {SOURCE_LABELS[discovery.filters.source]} · {PRESET_LABELS[discovery.filters.preset]} · Every 20s
        </span>
      </div>
      {detailsOpen && (
        <section className="discovery-details-panel" aria-label="Scan coverage details">
          <dl className="discovery-details-grid">
            <div><dt>Discovered (union)</dt><dd>{cov.discovered}</dd></div>
            <div><dt>Checked in selected source</dt><dd>{cov.checked} / {cov.inScope}</dd></div>
            <div><dt>Matches</dt><dd>{cov.matched}</dd></div>
            <div><dt>Near (1 rule away)</dt><dd>{cov.near}</dd></div>
            <div><dt>No match</dt><dd>{cov.noMatch}</dd></div>
            <div><dt>Missing / unverified</dt><dd>{cov.missing}</dd></div>
            <div><dt>Waiting</dt><dd>{cov.pending}</dd></div>
            <div><dt>Deferred by pacing</dt><dd>{cov.deferred}</dd></div>
            <div><dt>Outside scan universe</dt><dd>{cov.ineligible}</dd></div>
            <div><dt>Filtered out of checked</dt><dd>{cov.filtered}</dd></div>
            <div><dt>Failed</dt><dd>{cov.failed}</dd></div>
            <div><dt>Deduplicated</dt><dd>{cov.deduplicatedCount}</dd></div>
            <div><dt>Broker rows</dt><dd>{cov.brokerCount}</dd></div>
            <div><dt>Leaders / watchlists</dt><dd>{cov.leaderCount} / {cov.watchlistCount}</dd></div>
          </dl>
          <p style={{ margin: "10px 0 0", fontSize: 12, color: "var(--ink2)" }}>
            Sample covers active IBKR preset rows merged by conid with published RS leaders and local watchlists — not the entire exchange.
            Last broker refresh: {formatEtTime(discovery.sourceAsOf)}. Last evidence check: {formatEtTime(discovery.lastCheckedAt)}.
          </p>
        </section>
      )}
    </div>
  );
}
