import { describe, expect, it } from "vitest";
import type { DepthWireEvent, LiquidityFeed, QuoteWireEvent } from "@/types/microstructure";
import { buildDepthView, DEPTH_STALE_MS, selectVisibleBars } from "./depthView";

const NOW = 1_700_000_010_000;

function makeDepth(overrides: Partial<DepthWireEvent> = {}): DepthWireEvent {
  return {
    type: "tws_depth_update",
    conid: 101,
    bids: [
      { price: 99.96, size: 450, market_maker: "NSDQ" },
      { price: 99.95, size: 920, market_maker: "ARCA" },
      { price: 99.94, size: 310, market_maker: "BATS" },
      { price: 99.93, size: 640, market_maker: "EDGX" },
      { price: 99.92, size: 180, market_maker: "IEX" },
    ],
    asks: [
      { price: 99.98, size: 260, market_maker: "ARCA" },
      { price: 99.99, size: 580, market_maker: "NSDQ" },
      { price: 100.0, size: 1200, market_maker: "BATS" },
      { price: 100.01, size: 350, market_maker: "EDGX" },
      { price: 100.02, size: 780, market_maker: "NSDQ" },
    ],
    entitlement: "live",
    unavailable_reason: null,
    connection_id: "conn-1",
    sequence: 1,
    observed_at: new Date(NOW - 500).toISOString(),
    depth_status: "ready",
    error_code: null,
    is_smart_depth: true,
    ...overrides,
  };
}

function makeQuote(overrides: Partial<QuoteWireEvent> = {}): QuoteWireEvent {
  return {
    type: "tws_quote",
    conid: 101,
    last: 99.97,
    bid: 99.96,
    ask: 99.98,
    bid_size: 450,
    ask_size: 260,
    entitlement: "live",
    unavailable_reason: null,
    received_at: new Date(NOW - 400).toISOString(),
    age_seconds: 0.4,
    freshness: "fresh",
    entry_data_eligible: true,
    ...overrides,
  };
}

function makeFeed(overrides: Partial<LiquidityFeed> = {}): LiquidityFeed {
  return {
    connectionId: "conn-1",
    socketStatus: "open",
    depth: makeDepth(),
    depthObservedAtMs: NOW - 500,
    depthReceivedAtMs: NOW - 500,
    quote: makeQuote(),
    quoteReceivedAtMs: NOW - 400,
    lastError: null,
    ...overrides,
  };
}

describe("buildDepthView", () => {
  it("never renews old or undated depth on replay or treats non-live depth as current", () => {
    for (const depth of [
      makeDepth({ observed_at: new Date(NOW - 5000).toISOString() }),
      makeDepth({ observed_at: null }), makeDepth({ entitlement: "frozen" }),
      makeDepth({ observed_at: new Date(NOW + 1000).toISOString() }),
    ]) {
      const feed = makeFeed({ depth, depthReceivedAtMs: NOW });
      const view = buildDepthView(feed, null, NOW);
      expect(view.mode).toBe("quote_only");
      expect(view.bars).toHaveLength(0);
    }
  });

  it("does not show unknown, expired or unverified fallback quotes as live", () => {
    for (const quote of [
      makeQuote({ entitlement: "unknown" }), makeQuote({ received_at: null }),
      makeQuote({ freshness: "unknown" }), makeQuote({ age_seconds: 6 }),
      makeQuote({ received_at: new Date(NOW - 5000).toISOString() }),
    ]) {
      const result = buildDepthView(makeFeed({ depth: null, quote, quoteReceivedAtMs: NOW }), null, NOW);
      expect(result.bestBid).toBeNull();
      expect(result.spreadLabel).toBeNull();
    }
  });

  it("computes exact decimal distance, ascending sides, shared scaling, and exact match", () => {
    const view = buildDepthView(makeFeed(), { price: 100.0, direction: "long" }, NOW);
    expect(view.mode).toBe("depth");
    expect(view.statusLabel).toBe("SMART depth");
    expect(view.spreadLabel).toBe("2¢");
    expect(view.entryDistanceLabel).toBe("2¢ above the ask · SMART depth");
    expect(view.entryRelation).toEqual({ kind: "exact", side: "ask", price: 100, displayedSize: 1200 });
    expect(view.entrySummaryText).toBe("1,200 offered here");
    expect(view.bids.map((b) => b.price)).toEqual([99.92, 99.93, 99.94, 99.95, 99.96]);
    expect(view.asks.map((a) => a.price)).toEqual([99.98, 99.99, 100, 100.01, 100.02]);
    expect(view.maxVisibleSize).toBe(1200);
    expect(view.asks[2].isEntryMatch).toBe(true);
    expect(view.asks[2].heightPct).toBe(100);
  });

  it("supports short direction against best bid, in-between levels, and outside visible depth", () => {
    const shortMatch = buildDepthView(makeFeed(), { price: 99.95, direction: "short" }, NOW);
    expect(shortMatch.entryDistanceLabel).toBe("1¢ below the bid · SMART depth");
    expect(shortMatch.entryRelation).toEqual({ kind: "exact", side: "bid", price: 99.95, displayedSize: 920 });
    expect(shortMatch.entrySummaryText).toBe("920 bid here");

    const between = buildDepthView(makeFeed(), { price: 99.97, direction: "long" }, NOW);
    expect(between.entryRelation).toEqual({ kind: "between", afterIndex: 4, label: "No displayed order at this price" });
    expect(between.entrySummaryText).toBe("No displayed order at this price");

    const below = buildDepthView(makeFeed(), { price: 99.5, direction: "long" }, NOW);
    expect(below.entryRelation).toEqual({ kind: "outside", position: "below", label: "Outside visible depth" });

    const above = buildDepthView(makeFeed(), { price: 101.25, direction: "long" }, NOW);
    expect(above.entryRelation).toEqual({ kind: "outside", position: "above", label: "Outside visible depth" });
  });

  it("combines distinct venues at equal prices and drops duplicate identical venue or malformed rows", () => {
    const depth = makeDepth({
      bids: [
        { price: 99.96, size: 200, market_maker: "ARCA" },
        { price: 99.96, size: 300, market_maker: "NSDQ" },
        { price: 99.96, size: 999, market_maker: "ARCA" }, // duplicate venue ignored
        { price: Number.NaN, size: 100, market_maker: "IEX" },
        { price: 99.95, size: -50, market_maker: "BATS" },
      ],
      asks: [],
    });
    const view = buildDepthView(makeFeed({ depth, quote: null, quoteReceivedAtMs: null }), null, NOW);
    expect(view.bids).toHaveLength(1);
    expect(view.asks).toHaveLength(0);
    expect(view.bids[0].size).toBe(500);
    expect(view.bids[0].venueCount).toBe(2);
    expect(view.bestBid).toBe(99.96);
    expect(view.bestAsk).toBeNull();
  });

  it("hides stale depth after 5 seconds while preserving independently fresh Level 1 quote", () => {
    const feed = makeFeed({ depthReceivedAtMs: NOW - DEPTH_STALE_MS - 1, quoteReceivedAtMs: NOW - 300 });
    const view = buildDepthView(feed, { price: 100.0, direction: "long" }, NOW);
    expect(view.mode).toBe("quote_only");
    expect(view.statusLabel).toBe("No recent depth");
    expect(view.bars).toEqual([]);
    expect(view.bestBid).toBe(99.96);
    expect(view.bestAsk).toBe(99.98);
    expect(view.spreadLabel).toBe("2¢");
    expect(view.entryDistanceLabel).toBe("2¢ above the ask · Live quote");
    expect(view.entrySummaryText).toBeNull();
  });

  it("labels delayed quotes, hides frozen/expired quotes, and suppresses comparisons on crossed or conflicting feeds", () => {
    const delayed = buildDepthView(
      makeFeed({ depth: makeDepth({ depth_status: "unavailable", unavailable_reason: "Depth not subscribed." }), quote: makeQuote({ entitlement: "delayed" }) }),
      { price: 100.0, direction: "long" },
      NOW,
    );
    expect(delayed.mode).toBe("quote_only");
    expect(delayed.statusLabel).toBe("Delayed quote");
    expect(delayed.quoteDelayed).toBe(true);
    expect(delayed.spreadLabel).toBeNull();
    expect(delayed.entryDistanceLabel).toBeNull();

    const frozen = buildDepthView(
      makeFeed({ depth: makeDepth({ depth_status: "unavailable", unavailable_reason: "No depth." }), quote: makeQuote({ entitlement: "frozen" }) }),
      null,
      NOW,
    );
    expect(frozen.mode).toBe("unavailable");
    expect(frozen.bestBid).toBeNull();
    expect(frozen.bestAsk).toBeNull();

    const conflict = buildDepthView(
      makeFeed({ quote: makeQuote({ bid: 100.05, ask: 100.06 }) }),
      { price: 100.0, direction: "long" },
      NOW,
    );
    expect(conflict.statusDetail).toContain("conflict");
    expect(conflict.entryDistanceLabel).toBeNull();
    expect(conflict.spreadLabel).toBeNull();

    const crossedQuote = buildDepthView(
      makeFeed({ quote: makeQuote({ bid: 100.05, ask: 100.01 }) }),
      { price: 100, direction: "long" }, NOW,
    );
    expect(crossedQuote.entryDistanceLabel).toBeNull();
    expect(crossedQuote.spreadLabel).toBeNull();

    const crossedBook = buildDepthView(
      makeFeed({ depth: makeDepth({ bids: [{ price: 100.05, size: 100 }], asks: [{ price: 100.0, size: 100 }] }), quote: null, quoteReceivedAtMs: null }),
      { price: 100.0, direction: "long" },
      NOW,
    );
    expect(crossedBook.mode).toBe("waiting");
    expect(crossedBook.statusLabel).toBe("Book crossed");
  });

  it("clips narrow layouts while preserving both sides and disclosing clipped ranges", () => {
    const view = buildDepthView(makeFeed(), { price: 100.0, direction: "long" }, NOW);
    const compact = selectVisibleBars(view, true);
    expect(compact.bars).toHaveLength(6);
    expect(compact.bars.filter((b) => b.side === "bid")).toHaveLength(3);
    expect(compact.bars.filter((b) => b.side === "ask")).toHaveLength(3);
    expect(compact.clippedBids).toBe(2);
    expect(compact.clippedAsks).toBe(2);
    expect(compact.disclosure).toContain("2 deeper bids");
    expect(compact.disclosure).toContain("2 higher asks");
  });
});
