import type { CSSProperties } from "react";
import { useQuery } from "@tanstack/react-query";
import type { DepthBookState, DepthLevel, MicrostructureSnapshot } from "@/types/microstructure";
import { TermHint } from "../components/TermHint";
import { useFoundationPreferences } from "../preferences";
import { ideasApi } from "./api";
import { useDepthStream } from "./useDepthStream";
import type { IdeasConnection } from "./useIdeasMarket";
import "./microstructure.css";

const quoteClock = new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit", timeZone: "America/New_York" });

export function MicrostructureCard({ conid, symbol, connection }: { conid: number; symbol: string; connection: IdeasConnection }) {
  const enabled = useFoundationPreferences((s) => s.showLevel2Card);
  const online = connection === "connected";
  const ready = enabled && online && conid > 0;
  const book = useDepthStream(conid, ready);
  const micro = useQuery({
    queryKey: ["ideas", "microstructure", conid],
    queryFn: ({ signal }) => ideasApi.microstructure(conid, signal),
    enabled: ready,
    refetchInterval: ready ? 30_000 : false,
    retry: false,
  });

  if (!enabled) return null;
  const snapshot = micro.data;
  const verdict = snapshot?.verdict_label ?? (ready && micro.isPending ? "Checking liquidity…" : "Liquidity unavailable");
  const quote = snapshot && micro.dataUpdatedAt ? quoteClock.format(micro.dataUpdatedAt) : null;

  return <section className="foundation-card microstructure-card" aria-label={`${symbol} liquidity and depth`}>
    <header className="microstructure-header">
      <h3>Liquidity &amp; Order Book</h3>
      <span className="foundation-badge" data-verdict={snapshot?.verdict}>{verdict}</span>
      <span className="microstructure-symbol">{symbol}{quote && ` · ${online && !micro.isError ? "Quote retrieved" : "Last quote"} at ${quote} ET`}</span>
    </header>
    <div className="microstructure-content">
      <LiquidityMetrics snapshot={snapshot} />
      <DepthBook book={book} connection={connection} />
    </div>
  </section>;
}

function LiquidityMetrics({ snapshot }: { snapshot?: MicrostructureSnapshot }) {
  const spread = snapshot?.spread_cents == null ? "Unavailable"
    : `${snapshot.spread_cents.toFixed(1)}¢${snapshot.spread_bps != null ? ` (${snapshot.spread_bps.toFixed(1)} bps)` : ""}`;
  return <dl className="microstructure-metrics">
    <div><dt>Spread</dt><dd>{spread}</dd></div>
    <div><dt><TermHint term="rvol" /></dt><dd>{snapshot?.rvol == null ? "Unavailable" : `${snapshot.rvol.toFixed(2)}×`}</dd></div>
  </dl>;
}

function depthMessage(book: DepthBookState, connection: IdeasConnection) {
  if (connection === "checking" || (connection === "connected" && (book.status === "idle" || book.status === "connecting"))) {
    return "Connecting to Level 2…";
  }
  if (connection === "disconnected") return "Level 2 is unavailable while IBKR is disconnected.";
  if (connection === "unavailable" || book.status === "unavailable") {
    return book.updatedAt ? "Showing the last Level 2 quotes. The feed is unavailable." : "Level 2 feed unavailable.";
  }
  return book.bids.length || book.asks.length ? null : "No Level 2 quotes received from IBKR.";
}

function DepthBook({ book, connection }: { book: DepthBookState; connection: IdeasConnection }) {
  const maxSize = Math.max(1, ...book.bids.map(({ size }) => size), ...book.asks.map(({ size }) => size));
  const message = depthMessage(book, connection);
  return <div className="depth-book" aria-label="Level 2 order book">
    <div className="depth-grid">
      <DepthSide side="bids" levels={book.bids} maxSize={maxSize} />
      <DepthSide side="asks" levels={book.asks} maxSize={maxSize} />
    </div>
    {message && <p className="depth-status" role="status">{message}</p>}
  </div>;
}

function DepthSide({ side, levels, maxSize }: { side: "bids" | "asks"; levels: DepthLevel[]; maxSize: number }) {
  const label = side === "bids" ? "Bids" : "Asks";
  return <table className="depth-side" data-side={side}>
    <thead><tr><th scope="col">{label}</th><th scope="col">Price</th><th scope="col">Size</th></tr></thead>
    <tbody>{levels.length === 0 ? <tr><td aria-label={`No ${side}`} /><td>—</td><td>—</td></tr> : levels.map((level) =>
      <tr key={level.position} style={{ "--depth-fill": `${Math.round((level.size / maxSize) * 100)}%` } as CSSProperties}>
        <td aria-hidden="true" /><td>${level.price.toFixed(2)}</td><td>{level.size.toLocaleString("en-US")}</td>
      </tr>)}</tbody>
  </table>;
}
