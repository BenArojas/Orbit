import { useRef } from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { CandleData } from "@/modules/parallax/api";
import type { ChartSessionOverlays } from "@/types/chartPlanOverlay";
import type { ChartStreamBar } from "@/types/chartStream";
import type { ChartEvidence } from "./api";
import { chartIndicatorIds } from "./chartIndicators";
import { isSessionOverlayWindow, type ChartViewportPreset } from "./chartRange";
import { ChartUnavailable } from "./ChartUnavailable";
import { createPriceChart } from "./ideasPriceChartFactory";
import { PriceChartBoundary } from "./PriceChartBoundary";
import { useIdeasPriceChart } from "./useIdeasPriceChart";
import { useSessionOverlays } from "./useSessionOverlays";

vi.mock("./ideasPriceChartFactory", () => ({ createPriceChart: vi.fn() }));

const day = 86_400;
const preset: ChartViewportPreset = { timeframe: "1min", range: "all" };
const noStream: ChartStreamBar[] = [];

function setupFrameObserver() {
  const frames = new Map<number, FrameRequestCallback>();
  let frameNumber = 0;
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    frames.set(++frameNumber, callback);
    return frameNumber;
  });
  vi.stubGlobal("cancelAnimationFrame", (id: number) => frames.delete(id));
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
  return () => act(() => {
    const pending = [...frames.values()];
    frames.clear();
    pending.forEach((callback) => callback(0));
  });
}

function fixtureChart() {
  let candles: CandleData[] = [];
  let overlayTimes: number[] = [];
  let disposed = false;
  let onLogicalUpdate: () => void = () => {};
  let onCandlesUpdate: () => void = () => {};
  const allTimes = () => [...new Set([...candles.map(({ time }) => time), ...overlayTimes])].sort((a, b) => a - b);
  const logicalRange = () => candles.length ? { from: 0, to: allTimes().length - 1 } : null;
  const writeVwap = vi.fn((points: { time: number }[]) => {
    overlayTimes = points.map(({ time }) => time);
    onLogicalUpdate();
  });
  const scale = {
    applyOptions: vi.fn(), fitContent: () => onLogicalUpdate(), getVisibleLogicalRange: logicalRange,
    setVisibleLogicalRange: () => onLogicalUpdate(),
    subscribeVisibleLogicalRangeChange: (callback: () => void) => { onLogicalUpdate = callback; },
    unsubscribeVisibleLogicalRangeChange: vi.fn(),
  };
  const chart = {
    api: { timeScale: () => scale, subscribeCrosshairMove: vi.fn(), applyOptions: vi.fn(), remove: vi.fn(),
      addSeries: vi.fn(() => ({ setData: writeVwap })) },
    candles: {
      setData: (bars: CandleData[]) => { candles = bars; onCandlesUpdate(); onLogicalUpdate(); },
      dataByIndex: (index: number) => candles.find(({ time }) => time === allTimes()[index]),
      data: () => candles, applyOptions: vi.fn(), createPriceLine: vi.fn(), removePriceLine: vi.fn(),
      subscribeDataChanged: (callback: () => void) => { onCandlesUpdate = callback; },
      unsubscribeDataChanged: vi.fn(),
    },
    volume: { setData: vi.fn(), applyOptions: vi.fn() },
    lines: Object.fromEntries(chartIndicatorIds.map((id) => [id, { setData: vi.fn(), applyOptions: vi.fn() }])),
    isDisposed: () => disposed, markDisposed: () => { disposed = true; },
  };
  vi.mocked(createPriceChart).mockReturnValue(chart as unknown as ReturnType<typeof createPriceChart>);
  return writeVwap;
}

function Viewport({ data }: { data: ChartEvidence }) {
  const host = useRef<HTMLDivElement>(null);
  const detachDrawings = useRef<(() => void) | null>(null);
  const { chart, visibleSeconds } = useIdeasPriceChart({
    host, detachDrawings, data, active: chartIndicatorIds, theme: "light", liveBars: noStream, preset,
  });
  const visible = isSessionOverlayWindow(data.timeframe, visibleSeconds);
  useSessionOverlays(chart?.api ?? null, chart?.candles ?? null, data.candles, data.overlays, visible, chart?.isDisposed);
  return <div ref={host}>{visible ? "Short candle window" : "Broad or pending"}</div>;
}

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

it("keeps VWAP outside the historical candle window from changing the viewport or causing duplicate writes", () => {
  const flush = setupFrameObserver();
  const writeVwap = fixtureChart();
  const candles = [2 * day, 9 * day].map((time) => ({ time, open: 20, close: 20, low: 19, high: 21, volume: 1 }));
  const overlays: ChartSessionOverlays = {
    atr_14: null, pdh: 21, pdc: null, pdl: null, pmh: null, pml: null, extended_hours_included: false,
    vwap: [day, 2 * day, 9 * day, 12 * day].map((time) => ({ time, value: 20 })),
  };
  const data = { timeframe: "1min", candles, series: {}, overlays } as ChartEvidence;
  const { rerender } = render(<Viewport data={data} />);
  expect(writeVwap).not.toHaveBeenCalled();
  flush();
  flush();
  expect(screen.getByText("Short candle window")).toBeTruthy();
  expect(writeVwap).toHaveBeenCalledExactlyOnceWith([{ time: 2 * day, value: 20 }, { time: 9 * day, value: 20 }]);
  rerender(<Viewport data={{ ...data, overlays: { ...overlays, vwap: overlays.vwap.map((point) => ({ ...point })) } }} />);
  flush();
  expect(writeVwap).toHaveBeenCalledTimes(1);
  expect(screen.getByText("Short candle window")).toBeTruthy();
});

it("contains a price chart renderer failure and replaces the plot on retry", async () => {
  const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
  let broken = true;
  function Plot() {
    if (broken) throw new Error("Fixture chart renderer error");
    return <div>Price canvas loaded</div>;
  }
  render(<><button>Change symbol</button><div>Liquidity &amp; Order Book</div>
    <PriceChartBoundary resetKey="fixture:daily" onRetry={async () => { broken = false; }}
      recovery={(retry, pending) => <ChartUnavailable symbol="CRWV" timeframe="1d"
        reason={pending ? "loading" : "renderer-unavailable"} onRetry={retry} />}>
      <Plot />
    </PriceChartBoundary></>);
  expect(screen.getByText("Chart couldn’t open")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Change symbol" })).toBeTruthy();
  expect(screen.getByText("Liquidity & Order Book")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Retry chart" }));
  expect(await screen.findByText("Price canvas loaded")).toBeTruthy();
  consoleError.mockRestore();
});
