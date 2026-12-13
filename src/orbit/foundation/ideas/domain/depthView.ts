import type {
  AggregatedDepthBar,
  CompactBarSelection,
  UsableQuote,
  DepthLevel,
  DepthView,
  DepthWireEvent,
  EntryBookRelation,
  EntryReference,
  LiquidityFeed,
  QuoteWireEvent,
} from "@/types/microstructure";

export const DEPTH_STALE_MS = 5_000;
export const QUOTE_STALE_MS = 5_000;
const PRICE_SCALE = 10_000;

export function toPriceUnits(price: number): number {
  return Math.round(price * PRICE_SCALE);
}

export function formatPrice(price: number): string {
  const units = toPriceUnits(price);
  if (units % 100 === 0) return (units / PRICE_SCALE).toFixed(2);
  return (units / PRICE_SCALE).toFixed(4).replace(/0+$/, "");
}

export function formatPriceDelta(absUnits: number): string {
  const cents = absUnits / 100;
  if (cents < 100) {
    const label = Number.isInteger(cents) ? String(cents) : cents.toFixed(2).replace(/\.?0+$/, "");
    return `${label}¢`;
  }
  return `$${(absUnits / PRICE_SCALE).toFixed(2)}`;
}

function expiresAt(stamp: string | null, received: number | null, ttl: number, age = 0): number {
  const source = Date.parse(stamp ?? "");
  if (received === null || !Number.isFinite(source) || source > received || age < 0) return 0;
  return Math.min(source, received - age * 1000) + ttl;
}

export function nextFeedExpiry(feed: LiquidityFeed, now: number): number {
  const depth = expiresAt(feed.depth?.observed_at ?? null, feed.depthReceivedAtMs, DEPTH_STALE_MS);
  const quote = expiresAt(feed.quote?.received_at ?? null, feed.quoteReceivedAtMs, QUOTE_STALE_MS,
    feed.quote?.age_seconds ?? 0);
  return Math.min(...[depth, quote].filter(at => at > now));
}

function evaluateQuote(quote: QuoteWireEvent | null, receivedAtMs: number | null, nowMs: number): UsableQuote | null {
  if (!quote || receivedAtMs === null || receivedAtMs > nowMs) return null;
  if (quote.entitlement !== "live" && quote.entitlement !== "delayed") return null;
  if (quote.freshness !== "fresh" ||
      nowMs >= expiresAt(quote.received_at, receivedAtMs, QUOTE_STALE_MS, quote.age_seconds ?? 0)) return null;
  const bid = quote.bid !== null && Number.isFinite(quote.bid) && quote.bid > 0 ? quote.bid : null;
  const ask = quote.ask !== null && Number.isFinite(quote.ask) && quote.ask > 0 ? quote.ask : null;
  if (bid === null && ask === null) return null;
  const bidUnits = bid !== null ? toPriceUnits(bid) : null;
  const askUnits = ask !== null ? toPriceUnits(ask) : null;
  if (bidUnits !== null && askUnits !== null && bidUnits >= askUnits) return null;
  const delayed = quote.entitlement === "delayed";
  return { bid, ask, bidUnits, askUnits, delayed, sourceLabel: delayed ? "Delayed quote" : "Live quote" };
}

function aggregateSide(levels: DepthLevel[], side: "bid" | "ask"): AggregatedDepthBar[] {
  const buckets = new Map<number, { price: number; size: number; venues: Set<string>; unnamed: number }>();
  for (const level of levels) {
    if (!Number.isFinite(level.price) || !Number.isFinite(level.size) || level.price <= 0 || level.size <= 0) continue;
    const units = toPriceUnits(level.price);
    const current = buckets.get(units) ?? { price: units / PRICE_SCALE, size: 0, venues: new Set<string>(), unnamed: 0 };
    const venue = level.market_maker?.trim().toUpperCase() || "";
    if (venue) {
      if (current.venues.has(venue)) continue;
      current.venues.add(venue);
    } else {
      if (current.unnamed) continue;
      current.unnamed += 1;
    }
    current.size += level.size;
    buckets.set(units, current);
  }
  const sorted = [...buckets.entries()].sort((a, b) => (side === "bid" ? b[0] - a[0] : a[0] - b[0])).slice(0, 5);
  const ascending = side === "bid" ? sorted.reverse() : sorted;
  return ascending.map(([priceUnits, item]) => ({
    side,
    price: item.price,
    priceUnits,
    size: item.size,
    heightPct: 0,
    isEntryMatch: false,
    venueCount: item.venues.size + item.unnamed,
  }));
}

function validEntry(entry: EntryReference | null): EntryReference | null {
  if (!entry || !Number.isFinite(entry.price) || entry.price <= 0) return null;
  return entry;
}

function buildEntryRelation(bars: AggregatedDepthBar[], entry: EntryReference | null): EntryBookRelation {
  if (!entry || bars.length === 0) return { kind: "none" };
  const entryUnits = toPriceUnits(entry.price);
  const exact = bars.find((bar) => bar.priceUnits === entryUnits);
  if (exact) {
    exact.isEntryMatch = true;
    return { kind: "exact", side: exact.side, price: exact.price, displayedSize: exact.size };
  }
  if (entryUnits < bars[0].priceUnits) return { kind: "outside", position: "below", label: "Outside visible depth" };
  if (entryUnits > bars[bars.length - 1].priceUnits) return { kind: "outside", position: "above", label: "Outside visible depth" };
  let afterIndex = 0;
  for (let i = 0; i < bars.length - 1; i += 1) {
    if (bars[i].priceUnits < entryUnits && entryUnits < bars[i + 1].priceUnits) {
      afterIndex = i;
      break;
    }
  }
  return { kind: "between", afterIndex, label: "No displayed order at this price" };
}

function formatEntrySummary(relation: EntryBookRelation): string | null {
  if (relation.kind === "exact") {
    const verb = relation.side === "ask" ? "offered here" : "bid here";
    return `${relation.displayedSize.toLocaleString("en-US")} ${verb}`;
  }
  return relation.kind === "between" || relation.kind === "outside" ? relation.label : null;
}

function formatDistanceToOpposite(
  entry: EntryReference | null,
  bestBidUnits: number | null,
  bestAskUnits: number | null,
  sourceNote: string | null,
): string | null {
  if (!entry) return null;
  const targetUnits = entry.direction === "long" ? bestAskUnits : bestBidUnits;
  if (targetUnits === null) return null;
  const sideWord = entry.direction === "long" ? "ask" : "bid";
  const diff = toPriceUnits(entry.price) - targetUnits;
  const suffix = sourceNote ? ` · ${sourceNote}` : "";
  if (diff === 0) return `At the ${sideWord}${suffix}`;
  return `${formatPriceDelta(Math.abs(diff))} ${diff > 0 ? "above" : "below"} the ${sideWord}${suffix}`;
}

function formatSpread(bidUnits: number | null, askUnits: number | null): string | null {
  if (bidUnits === null || askUnits === null || askUnits < bidUnits) return null;
  return formatPriceDelta(askUnits - bidUnits);
}

function quoteIsCrossed(feed: LiquidityFeed, now: number): boolean {
  const quote = feed.quote;
  if (!quote || quote.entitlement !== "live" || quote.freshness !== "fresh") return false;
  if (quote.bid === null || quote.ask === null || quote.ask <= 0 || quote.bid < quote.ask) return false;
  return now < expiresAt(quote.received_at, feed.quoteReceivedAtMs, QUOTE_STALE_MS, quote.age_seconds ?? 0);
}

function isConflicting(bookBid: number | null, bookAsk: number | null, quote: UsableQuote | null): boolean {
  if (!quote) return false;
  if (bookBid !== null && quote.askUnits !== null && bookBid >= quote.askUnits) return true;
  if (bookAsk !== null && quote.bidUnits !== null && quote.bidUnits >= bookAsk) return true;
  return false;
}

function depthAgeFresh(depth: DepthWireEvent | null, receivedAtMs: number | null, nowMs: number): boolean {
  return depth?.depth_status === "ready" && depth.entitlement === "live" &&
    receivedAtMs !== null && receivedAtMs <= nowMs &&
    nowMs < expiresAt(depth.observed_at, receivedAtMs, DEPTH_STALE_MS);
}

function buildFallbackView(
  feed: LiquidityFeed,
  quote: UsableQuote | null,
  entry: EntryReference | null,
  statusTone: DepthView["statusTone"],
  statusLabel: string,
  statusDetail: string | null,
  mode: DepthView["mode"],
  announcement: string | null,
): DepthView {
  const allowDerived = quote !== null && !quote.delayed && statusLabel !== "Book crossed";
  return {
    mode,
    statusTone,
    statusLabel,
    statusDetail,
    announcement,
    depthSourceLabel: null,
    quoteSourceLabel: quote?.sourceLabel ?? null,
    quoteDelayed: quote?.delayed ?? false,
    bestBid: quote?.bid ?? null,
    bestAsk: quote?.ask ?? null,
    spreadLabel: allowDerived ? formatSpread(quote.bidUnits, quote.askUnits) : null,
    entry,
    entryDistanceLabel: allowDerived
      ? formatDistanceToOpposite(entry, quote.bidUnits, quote.askUnits, quote.sourceLabel)
      : null,
    entryRelation: { kind: "none" },
    entrySummaryText: null,
    bids: [],
    asks: [],
    bars: [],
    maxVisibleSize: 0,
    lastDepthAtMs: feed.depthObservedAtMs ?? feed.depthReceivedAtMs,
  };
}

function buildReadyDepthView(
  feed: LiquidityFeed,
  depth: DepthWireEvent,
  quote: UsableQuote | null,
  entry: EntryReference | null,
  bids: AggregatedDepthBar[],
  asks: AggregatedDepthBar[],
  now: number,
): DepthView {
  const bars = [...bids, ...asks];
  const maxVisibleSize = Math.max(...bars.map((bar) => bar.size));
  for (const bar of bars) {
    bar.heightPct = maxVisibleSize > 0 ? Math.max(8, Math.round((bar.size / maxVisibleSize) * 100)) : 0;
  }
  const bookBid = bids.length ? bids[bids.length - 1].priceUnits : null;
  const bookAsk = asks.length ? asks[0].priceUnits : null;
  const conflict = quoteIsCrossed(feed, now) || isConflicting(bookBid, bookAsk, quote);
  const canCompare = !conflict && (!quote || !quote.delayed);
  const refBid = quote ? quote.bidUnits : bookBid;
  const refAsk = quote ? quote.askUnits : bookAsk;
  const depthSource = depth.is_smart_depth ? "SMART depth" : "Market depth";
  const sourceNote = quote && (quote.bidUnits !== bookBid || quote.askUnits !== bookAsk) ? quote.sourceLabel : depthSource;
  const relation = canCompare ? buildEntryRelation(bars, entry) : { kind: "none" as const };
  return {
    mode: "depth",
    statusTone: conflict ? "quiet" : "live",
    statusLabel: depthSource,
    statusDetail: conflict ? "Book and quote conflict. Comparisons paused." : null,
    announcement: conflict ? "Book and quote feeds conflict." : `${depthSource} connected.`,
    depthSourceLabel: depthSource,
    quoteSourceLabel: quote?.sourceLabel ?? null,
    quoteDelayed: quote?.delayed ?? false,
    bestBid: refBid !== null ? refBid / PRICE_SCALE : null,
    bestAsk: refAsk !== null ? refAsk / PRICE_SCALE : null,
    spreadLabel: canCompare ? formatSpread(refBid, refAsk) : null,
    entry,
    entryDistanceLabel: canCompare ? formatDistanceToOpposite(entry, refBid, refAsk, sourceNote) : null,
    entryRelation: relation,
    entrySummaryText: canCompare ? formatEntrySummary(relation) : null,
    bids,
    asks,
    bars,
    maxVisibleSize,
    lastDepthAtMs: feed.depthObservedAtMs ?? feed.depthReceivedAtMs,
  };
}

export function buildDepthView(feed: LiquidityFeed, rawEntry: EntryReference | null, nowMs: number): DepthView {
  const entry = validEntry(rawEntry);
  const quote = evaluateQuote(feed.quote, feed.quoteReceivedAtMs, nowMs);
  const depth = feed.depth;
  if (depth?.depth_status === "unavailable" || feed.socketStatus === "denied") {
    const detail = depth?.unavailable_reason ?? "Level 2 depth is unavailable for this stock.";
    return buildFallbackView(
      feed, quote, entry,
      quote ? (quote.delayed ? "delayed" : "live") : "unavailable",
      quote ? quote.sourceLabel : "Level 2 unavailable",
      detail, quote ? "quote_only" : "unavailable", detail,
    );
  }
  if (feed.socketStatus === "closed" || feed.socketStatus === "reconnecting") {
    const label = feed.socketStatus === "closed" ? "Feed disconnected" : "Reconnecting";
    return buildFallbackView(feed, null, entry, "quiet", label, "Waiting for fresh market data.", "waiting", label);
  }
  if (depth?.depth_status === "reset") {
    const detail = "Order book reset by IBKR. Waiting for fresh levels.";
    return buildFallbackView(feed, quote, entry, "quiet", "Depth reset", detail, quote ? "quote_only" : "waiting", detail);
  }
  if (depth?.connection_id !== feed.connectionId || !depthAgeFresh(depth, feed.depthReceivedAtMs, nowMs)) {
    const hadDepth = depth !== null && feed.depthReceivedAtMs !== null;
    const label = hadDepth ? "No recent depth" : quote ? quote.sourceLabel : "Waiting for depth";
    const detail = hadDepth ? "No valid depth update in the last 5 seconds." : "Waiting for IBKR market depth.";
    const tone: DepthView["statusTone"] = hadDepth ? "quiet" : quote ? (quote.delayed ? "delayed" : "live") : "quiet";
    return buildFallbackView(feed, quote, entry, tone, label, detail, quote ? "quote_only" : "waiting", hadDepth ? label : null);
  }
  const bids = aggregateSide(depth!.bids, "bid");
  const asks = aggregateSide(depth!.asks, "ask");
  const bookBid = bids.length ? bids[bids.length - 1].priceUnits : null;
  const bookAsk = asks.length ? asks[0].priceUnits : null;
  const crossedBook = bookBid !== null && bookAsk !== null && bookBid >= bookAsk;
  if (crossedBook || (bids.length === 0 && asks.length === 0)) {
    const detail = crossedBook ? "Bid meets or exceeds the ask. Comparisons paused." : "No displayed orders in visible depth.";
    return buildFallbackView(feed, quote, entry, "quiet", crossedBook ? "Book crossed" : "Empty book", detail, quote ? "quote_only" : "waiting", detail);
  }
  return buildReadyDepthView(feed, depth!, quote, entry, bids, asks, nowMs);
}

export function selectVisibleBars(view: DepthView, compact: boolean): CompactBarSelection {
  if (!compact || view.bars.length <= 6) {
    return { bars: view.bars, clippedBids: 0, clippedAsks: 0, disclosure: null };
  }
  const maxPerSide = 3;
  const visibleBids = view.bids.slice(-maxPerSide);
  const visibleAsks = view.asks.slice(0, maxPerSide);
  const clippedBids = view.bids.length - visibleBids.length;
  const clippedAsks = view.asks.length - visibleAsks.length;
  const parts: string[] = [];
  if (clippedBids > 0) parts.push(`${clippedBids} deeper ${clippedBids === 1 ? "bid" : "bids"}`);
  if (clippedAsks > 0) parts.push(`${clippedAsks} higher ${clippedAsks === 1 ? "ask" : "asks"}`);
  return {
    bars: [...visibleBids, ...visibleAsks],
    clippedBids,
    clippedAsks,
    disclosure: parts.length ? `Nearest levels shown (${parts.join(", ")} clipped)` : null,
  };
}
