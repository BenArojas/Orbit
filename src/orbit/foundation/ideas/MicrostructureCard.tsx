import { useQuery } from "@tanstack/react-query";
import { TermHint } from "../components/TermHint";
import { useFoundationPreferences } from "../preferences";
import { ideasApi } from "./api";
import { useDepthStream } from "./useDepthStream";

export function MicrostructureCard({ conid, symbol }: { conid: number; symbol: string }) {
  const enabled = useFoundationPreferences((s) => s.showLevel2Card);
  const book = useDepthStream(conid, enabled);
  const micro = useQuery({
    queryKey: ["ideas", "microstructure", conid],
    queryFn: () => ideasApi.microstructure(conid),
    enabled: enabled && conid > 0,
    refetchInterval: enabled ? 30_000 : false,
    retry: false,
  });

  if (!enabled) return null;
  const snap = micro.data;
  const maxSize = Math.max(
    1,
    ...book.bids.map((b) => b.size),
    ...book.asks.map((a) => a.size),
  );

  return (
    <section className="foundation-card microstructure-card" aria-label={`${symbol} liquidity and depth`}>
      <header className="ideas-row">
        <h3>Liquidity &amp; Order Book · {symbol}</h3>
        <span className="foundation-badge">{snap?.verdict_label ?? "Checking liquidity…"}</span>
      </header>
      <div className="microstructure-metrics live-mono">
        <div>
          <span>Spread</span>
          <strong>
            {snap?.spread_cents != null
              ? `${snap.spread_cents.toFixed(1)}¢ (${snap.spread_bps?.toFixed(1) ?? "—"} bps)`
              : "Unavailable"}
          </strong>
        </div>
        <div>
          <span><TermHint term="rvol" /></span>
          <strong>{snap?.rvol != null ? `${snap.rvol.toFixed(2)}x` : "Unavailable"}</strong>
        </div>
      </div>
      <div className="depth-grid live-mono" aria-label="Level 2 order book">
        <div>
          <strong>Bids</strong>
          {book.bids.length === 0 ? <p>Waiting for Level 2 bids…</p> : book.bids.map((lvl) => (
            <div key={`b-${lvl.position}`} className="depth-row">
              <span>${lvl.price.toFixed(2)}</span>
              <span>{lvl.size}</span>
              <span className="depth-bar bid" style={{ width: `${Math.round((lvl.size / maxSize) * 100)}%` }} />
            </div>
          ))}
        </div>
        <div>
          <strong>Asks</strong>
          {book.asks.length === 0 ? <p>Waiting for Level 2 asks…</p> : book.asks.map((lvl) => (
            <div key={`a-${lvl.position}`} className="depth-row">
              <span>${lvl.price.toFixed(2)}</span>
              <span>{lvl.size}</span>
              <span className="depth-bar ask" style={{ width: `${Math.round((lvl.size / maxSize) * 100)}%` }} />
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
