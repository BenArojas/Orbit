/**
 * DrawingsLayer — Bridges the DrawingManager (vendored library) with our
 * store, hooks, and server-persisted drawings.
 *
 * This is a "behavior" component that renders minimal DOM: a context menu
 * overlay when a drawing is right-clicked, and a "SNAP" indicator when
 * Shift is held in draw mode.
 *
 * Responsibilities:
 *   1. Attaches a DrawingManager to the chart on mount.
 *   2. Syncs server drawings (from useDrawings) into the manager.
 *   3. Captures multi-click anchor sequences in draw mode; fires
 *      useCreateDrawing on completion.
 *   4. Shift-to-snap: when Shift is held at click time, snaps the anchor
 *      to the nearest OHLC value on the closest candle.
 *   5. Bridges manager selection events → drawings store.
 *   6. Bridges store selectedDrawingId → manager.selectDrawing.
 *   7. Delete key: removes the selected drawing.
 *   8. Right-click context menu: delete, change color, width, style.
 *   9. drawingsHidden toggle: patches each drawing's visibility.
 *
 * Plan: docs/drawing-tools-plan.md, Branch 3.
 */

import { useEffect, useLayoutEffect, useRef, useState, useCallback } from "react";
import type { IChartApi, ISeriesApi, Time } from "lightweight-charts";

import {
  DrawingManager,
  HorizontalLine,
  TrendLine,
  Ray,
  Rectangle,
  VerticalLine,
  TextAnnotation,
  LongPosition,
  ShortPosition,
  Forecast,
  BarsPattern,
} from "@/lib/drawings";
import type { IDrawing, DrawingStyle, Anchor } from "@/lib/drawings";

import type {
  Drawing,
  DrawingAnchor,
  DrawingStylePayload,
  DrawingKind,
  CandleData,
} from "@/modules/parallax/api";
import { useDrawingsStore } from "@/store/drawings";
import {
  useDrawings,
  useCreateDrawing,
  useUpdateDrawing,
  useDeleteDrawing,
} from "@/hooks/useDrawings";
import { CORE_TOOLS, PROJECTION_TOOLS } from "./drawingsRegistry";

// ── Constants ─────────────────────────────────────────────────

// Stable default for the optional candles prop. Defaulting inline with `= []`
// creates a new array reference on every render, which retriggers the
// draw-mode effect and wipes pendingAnchorsRef between clicks.
const EMPTY_CANDLES: readonly CandleData[] = [];

const ANCHOR_COUNTS: Record<DrawingKind, number> = {
  horizontal_line: 1,
  trend_line: 2,
  ray: 2,
  rectangle: 2,
  vertical_line: 1,
  text: 1,
  long_position: 3,
  short_position: 3,
  forecast: 2,
  bars_pattern: 3,
};

/** Human-readable label per drawing kind — derived from the registry. */
const TOOL_LABELS: Record<DrawingKind, string> = Object.fromEntries(
  [...CORE_TOOLS, ...PROJECTION_TOOLS].map((t) => [t.id, t.label]),
) as Record<DrawingKind, string>;

/** Preset color swatches shown in the right-click color picker. */
const COLOR_PRESETS = [
  "#2962FF",
  "#00D4FF",
  "#FF4466",
  "#00FF88",
  "#FFB800",
  "#884DFF",
  "#FF8C00",
  "#FFFFFF",
] as const;

// ── Helpers ───────────────────────────────────────────────────

function toVendorStyle(s?: DrawingStylePayload | null): Partial<DrawingStyle> {
  if (!s) return {};
  const out: Partial<DrawingStyle> = {};
  if (s.line_color) out.lineColor = s.line_color;
  if (s.line_width) out.lineWidth = s.line_width;
  if (s.fill_color) out.fillColor = s.fill_color;
  return out;
}

function toVendorAnchor(a: DrawingAnchor): Anchor {
  return { time: a.time as Time, price: a.price };
}

function makeDrawingInstance(d: Drawing, hidePriceLabels = false): IDrawing | null {
  const id = String(d.id);
  const anchors = d.anchors.map(toVendorAnchor);
  const style = toVendorStyle(d.style);

  switch (d.kind) {
    case "horizontal_line": return new HorizontalLine(id, anchors, style, { showPrice: !hidePriceLabels });
    case "trend_line":      return new TrendLine(id, anchors, style);
    case "ray":             return new Ray(id, anchors, style);
    case "rectangle":       return new Rectangle(id, anchors, style);
    case "vertical_line":   return new VerticalLine(id, anchors, style);
    case "text":            return new TextAnnotation(id, anchors, style);
    case "long_position":   return new LongPosition(id, anchors, style);
    case "short_position":  return new ShortPosition(id, anchors, style);
    case "forecast":        return new Forecast(id, anchors, style);
    case "bars_pattern":    return new BarsPattern(id, anchors, style);
    default:                return null;
  }
}

/**
 * Snap the given price to the nearest OHLC value on the nearest candle.
 * Returns the original anchor unchanged if candles is empty.
 */
function snapToNearestOhlc(
  anchor: Anchor,
  candles: CandleData[],
): Anchor {
  if (candles.length === 0) return anchor;

  const clickTime = anchor.time as number;

  // Find closest candle by timestamp.
  let nearest = candles[0];
  let minDiff = Math.abs(nearest.time - clickTime);
  for (const c of candles) {
    const diff = Math.abs(c.time - clickTime);
    if (diff < minDiff) {
      minDiff = diff;
      nearest = c;
    }
  }

  // Snap price to closest OHLC value on that candle.
  const candidates = [nearest.open, nearest.high, nearest.low, nearest.close];
  let snappedPrice = candidates[0];
  let minPriceDiff = Math.abs(snappedPrice - anchor.price);
  for (const p of candidates) {
    const d = Math.abs(p - anchor.price);
    if (d < minPriceDiff) {
      minPriceDiff = d;
      snappedPrice = p;
    }
  }

  return { time: nearest.time as Time, price: snappedPrice };
}

// ── Context menu component ────────────────────────────────────

interface ContextMenuProps {
  x: number;
  y: number;
  drawingId: number;
  conid: number;
  onClose: () => void;
}

function DrawingContextMenu({ x, y, drawingId, conid, onClose }: ContextMenuProps) {
  const deleteDrawing = useDeleteDrawing(conid);
  const updateDrawing = useUpdateDrawing(conid);
  const setSelectedDrawingId = useDrawingsStore((s) => s.setSelectedDrawingId);

  const [sub, setSub] = useState<"color" | "width" | "style" | null>(null);

  const handleDelete = () => {
    deleteDrawing.mutate(drawingId);
    setSelectedDrawingId(null);
    onClose();
  };

  const handleColor = (color: string) => {
    updateDrawing.mutate({ id: drawingId, req: { style: { line_color: color } } });
    onClose();
  };

  const handleWidth = (w: number) => {
    updateDrawing.mutate({ id: drawingId, req: { style: { line_width: w } } });
    onClose();
  };

  const handleLineStyle = (ls: "solid" | "dashed" | "dotted") => {
    updateDrawing.mutate({ id: drawingId, req: { style: { line_style: ls } } });
    onClose();
  };

  // Close on click outside.
  useEffect(() => {
    const close = (e: MouseEvent) => {
      const el = document.getElementById("drawing-context-menu");
      if (el && !el.contains(e.target as Node)) onClose();
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [onClose]);

  return (
    <div
      id="drawing-context-menu"
      data-testid="drawing-context-menu"
      className="absolute z-50 min-w-[140px] overflow-hidden rounded-md border border-border bg-[var(--bg-2)] py-1 text-[11px] shadow-lg"
      style={{ left: x, top: y }}
      onContextMenu={(e) => e.preventDefault()}
    >
      {sub === null ? (
        <>
          <button
            className="flex w-full items-center px-3 py-1.5 text-left text-[var(--clr-red)] hover:bg-[var(--bg-3)]"
            onClick={handleDelete}
            data-testid="ctx-delete"
          >
            Delete
          </button>
          <div className="my-0.5 h-px bg-border" />
          <button
            className="flex w-full items-center justify-between px-3 py-1.5 text-left text-[var(--text-2)] hover:bg-[var(--bg-3)]"
            onClick={() => setSub("color")}
          >
            Change color <span className="opacity-50">›</span>
          </button>
          <button
            className="flex w-full items-center justify-between px-3 py-1.5 text-left text-[var(--text-2)] hover:bg-[var(--bg-3)]"
            onClick={() => setSub("width")}
          >
            Change width <span className="opacity-50">›</span>
          </button>
          <button
            className="flex w-full items-center justify-between px-3 py-1.5 text-left text-[var(--text-2)] hover:bg-[var(--bg-3)]"
            onClick={() => setSub("style")}
          >
            Change style <span className="opacity-50">›</span>
          </button>
        </>
      ) : sub === "color" ? (
        <div className="flex flex-wrap gap-1 p-2">
          {COLOR_PRESETS.map((c) => (
            <button
              key={c}
              aria-label={c}
              className="h-5 w-5 rounded-sm border border-transparent hover:border-white/40"
              style={{ background: c }}
              onClick={() => handleColor(c)}
            />
          ))}
        </div>
      ) : sub === "width" ? (
        <>
          {([1, 2, 3, 4] as const).map((w) => (
            <button
              key={w}
              className="flex w-full items-center px-3 py-1.5 text-left text-[var(--text-2)] hover:bg-[var(--bg-3)]"
              onClick={() => handleWidth(w)}
            >
              {w}px
            </button>
          ))}
        </>
      ) : (
        <>
          {(["solid", "dashed", "dotted"] as const).map((ls) => (
            <button
              key={ls}
              className="flex w-full items-center px-3 py-1.5 capitalize text-left text-[var(--text-2)] hover:bg-[var(--bg-3)]"
              onClick={() => handleLineStyle(ls)}
            >
              {ls}
            </button>
          ))}
        </>
      )}
    </div>
  );
}

// ── Props ─────────────────────────────────────────────────────

export function mountPendingDrawing(kind: DrawingKind, anchors: Anchor[], series: ISeriesApi<"Candlestick">,
  chart: IChartApi, container: HTMLDivElement, hidePriceLabels: boolean, pending: Set<IDrawing>) {
  const drawing = kind === "horizontal_line" ? new HorizontalLine("pending", anchors, {}, { showPrice: !hidePriceLabels })
    : kind === "trend_line" ? new TrendLine("pending", anchors) : null;
  if (!drawing) return () => {};
  drawing.attach(series, chart, container);
  pending.add(drawing);
  return () => {
    if (pending.delete(drawing)) drawing.detach();
  };
}

function listenForPlotClicks(chart: IChartApi, container: HTMLElement, onPoint: (point: { time: Time; x: number; y: number }) => void) {
  let start: { x: number; y: number } | null = null;
  const recordStart = (event: PointerEvent) => { start = { x: event.clientX, y: event.clientY }; };
  function handleClick(event: MouseEvent) {
    const moved = !start || Math.abs(event.clientX - start.x) + Math.abs(event.clientY - start.y) > 5;
    start = null;
    if (moved || !(event.target instanceof HTMLCanvasElement)) return;
    const bounds = container.getBoundingClientRect();
    const x = event.clientX - bounds.left - chart.priceScale("left").width();
    const y = event.clientY - bounds.top;
    if (x < 0 || x >= chart.timeScale().width() || y < 0 || y >= (chart.panes()[0]?.getHeight() ?? 0)) return;
    const time = chart.timeScale().coordinateToTime(x);
    if (time !== null) onPoint({ time, x, y });
  }
  container.addEventListener("pointerdown", recordStart);
  container.addEventListener("click", handleClick);
  return () => {
    container.removeEventListener("pointerdown", recordStart);
    container.removeEventListener("click", handleClick);
  };
}

function persistDragEdits(manager: DrawingManager, chart: IChartApi, container: HTMLElement,
  save: ReturnType<typeof useUpdateDrawing>["mutate"]) {
  let pending: { id: number; anchors: DrawingAnchor[] } | null = null;
  const unsubscribe = manager.on("drawing:updated", ({ drawing }) => {
    if (!(drawing instanceof TrendLine) && !(drawing instanceof HorizontalLine)) return;
    const anchors = drawing.anchors.flatMap(({ time, price }) =>
      typeof time === "number" ? [{ time, price }] : []);
    if (anchors.length !== drawing.anchors.length) return;
    if (!pending) chart.applyOptions({ handleScroll: { pressedMouseMove: false } });
    pending = { id: Number(drawing.id), anchors };
  });
  function onRelease(event: MouseEvent) {
    if (!pending) return;
    const edit = pending;
    pending = null;
    if (!container.contains(event.target as Node)) container.dispatchEvent(new MouseEvent("mouseup"));
    chart.applyOptions({ handleScroll: { pressedMouseMove: true } });
    save({ id: edit.id, req: { anchors: edit.anchors } });
  }
  window.addEventListener("mouseup", onRelease);
  return () => {
    window.removeEventListener("mouseup", onRelease);
    unsubscribe();
  };
}

interface DrawingsLayerProps {
  chart: IChartApi | null;
  series: ISeriesApi<"Candlestick"> | null;
  containerRef: React.RefObject<HTMLDivElement | null>;
  conid: number | null;
  /** Candle data — used for Shift-to-snap anchor snapping. */
  candles?: CandleData[];
  beforeChartRemove?: React.RefObject<(() => void) | null>;
  hidePriceLabels?: boolean;
  persistAnchorEdits?: boolean;
}

// ── Component ─────────────────────────────────────────────────

export default function DrawingsLayer({
  chart,
  series,
  containerRef,
  conid,
  candles = EMPTY_CANDLES as CandleData[],
  beforeChartRemove,
  hidePriceLabels = false,
  persistAnchorEdits = false,
}: DrawingsLayerProps) {
  const managerRef = useRef<DrawingManager | null>(null);
  const pendingDrawings = useRef(new Set<IDrawing>());
  const pendingAnchorsRef = useRef<Anchor[]>([]);

  const activeTool        = useDrawingsStore((s) => s.activeTool);
  const selectedDrawingId = useDrawingsStore((s) => s.selectedDrawingId);
  const drawingsHidden    = useDrawingsStore((s) => s.drawingsHidden);
  const setSelectedDrawingId = useDrawingsStore((s) => s.setSelectedDrawingId);
  const setActiveTool        = useDrawingsStore((s) => s.setActiveTool);

  const { data: drawingsData } = useDrawings(conid);
  const createDrawing = useCreateDrawing(conid ?? 0);
  const deleteDrawing = useDeleteDrawing(conid ?? 0);
  const { mutate: saveAnchors } = useUpdateDrawing(conid ?? 0);

  // Shift-to-snap tracking.
  const shiftHeldRef = useRef(false);
  const [shiftHeld, setShiftHeld] = useState(false);

  // Right-click context menu state.
  const [contextMenu, setContextMenu] = useState<{ x: number; y: number } | null>(null);
  const closeContextMenu = useCallback(() => setContextMenu(null), []);

  // Draw-mode state: how many anchors placed so far for the current drawing.
  const [pendingCount, setPendingCount] = useState(0);

  // Fingerprint map: drawing id → JSON of last-synced anchors+style.
  // Used by the sync effect to detect which drawings actually changed.
  const prevDataRef = useRef<Map<string, string>>(new Map());

  // Always-current ref for drawingsHidden so the async onSuccess callback
  // can read the live value without a stale closure.
  const drawingsHiddenRef = useRef(drawingsHidden);
  drawingsHiddenRef.current = drawingsHidden;

  // ── 1. Mount — attach DrawingManager ──────────────────────

  useLayoutEffect(() => {
    if (!chart || !series || !containerRef.current) return;

    const manager = new DrawingManager();
    manager.attach(chart, series, containerRef.current);
    managerRef.current = manager;
    const pending = pendingDrawings.current;
    function detachChart() {
      for (const drawing of pending) drawing.detach();
      pending.clear();
      manager.detach();
    }
    if (beforeChartRemove) beforeChartRemove.current = detachChart;

    const unsubSelected = manager.on("drawing:selected", (evt) => {
      const numId = evt.drawingId ? parseInt(evt.drawingId, 10) : null;
      setSelectedDrawingId(numId);
    });

    const unsubDeselected = manager.on("drawing:deselected", () => {
      setSelectedDrawingId(null);
    });

    const stopEdits = persistAnchorEdits ? persistDragEdits(manager, chart, containerRef.current, saveAnchors) : undefined;
    const stopSelection = persistAnchorEdits ? listenForPlotClicks(chart, containerRef.current, ({ x, y }) => {
      if (manager.getActiveTool()) return;
      const drawing = manager.hitTest({ x, y });
      if (drawing) manager.selectDrawing(drawing.id);
      else manager.deselectAll();
    }) : undefined;
    return () => {
      stopSelection?.();
      stopEdits?.();
      unsubSelected();
      unsubDeselected();
      detachChart();
      managerRef.current = null;
      if (beforeChartRemove) beforeChartRemove.current = null;
    };
  }, [chart, series, containerRef, setSelectedDrawingId, beforeChartRemove, persistAnchorEdits, saveAnchors]);

  // ── 2. Sync server drawings into the manager ───────────────
  //
  // Uses a fingerprint map to detect which drawings actually changed so
  // we only remove+re-add those — avoids unnecessary flicker on unrelated
  // query refetches (e.g. after another mutation).

  useLayoutEffect(() => {
    const manager = managerRef.current;
    if (!manager || !drawingsData) return;

    const serverIds = new Set(drawingsData.map((d) => String(d.id)));
    const managerIds = new Set(manager.getAllDrawings().map((d) => d.id));

    // Remove drawings no longer on the server.
    for (const id of managerIds) {
      if (!serverIds.has(id)) {
        manager.removeDrawing(id);
        prevDataRef.current.delete(id);
      }
    }

    // Add new drawings; re-add drawings whose anchors/style changed.
    // When the manager already has the drawing but prevDataRef has no
    // fingerprint (e.g. re-mount, hot reload, or pre-populated test
    // state), assume the drawing is unchanged and just record a baseline
    // fingerprint — re-adding would cause a needless visual flash.
    for (const drawing of drawingsData) {
      const id = String(drawing.id);
      const fp = JSON.stringify({ a: drawing.anchors, s: drawing.style });
      const isNew = !managerIds.has(id);
      const hasFingerprint = prevDataRef.current.has(id);
      const changed = !isNew && hasFingerprint && prevDataRef.current.get(id) !== fp;

      if (!isNew && !changed) {
        // Record fingerprint for future change detection.
        if (!hasFingerprint) prevDataRef.current.set(id, fp);
        continue;
      }
      const wasSelected = persistAnchorEdits && manager.getSelectedDrawing()?.id === id;
      if (changed) manager.removeDrawing(id);

      const instance = makeDrawingInstance(drawing, hidePriceLabels);
      if (instance) {
        instance.updateOptions({ visible: !drawingsHidden });
        manager.addDrawing(instance);
        if (wasSelected) manager.selectDrawing(id);
        prevDataRef.current.set(id, fp);
      }
    }
  }, [chart, series, drawingsData, drawingsHidden, hidePriceLabels, persistAnchorEdits]);

  // ── 3. Active tool — capture chart clicks ──────────────────

  useEffect(() => {
    const manager = managerRef.current;
    if (!manager || !chart || !series) return;

    pendingAnchorsRef.current = [];
    setPendingCount(0);

    if (!activeTool) {
      manager.setActiveTool(null);
      return;
    }

    manager.setActiveTool(activeTool);
    const needed = ANCHOR_COUNTS[activeTool];

    const handleClick = (params: { time?: Time; point?: { y: number } }) => {
      if (!params.point || !params.time) return;

      const price = series.coordinateToPrice(params.point.y);
      if (price == null) return;

      let anchor: Anchor = { time: params.time as Time, price };

      // Shift-to-snap: snap to nearest OHLC value.
      if (shiftHeldRef.current && candles.length > 0) {
        anchor = snapToNearestOhlc(anchor, candles);
      }

      pendingAnchorsRef.current.push(anchor);
      setPendingCount(pendingAnchorsRef.current.length);

      if (pendingAnchorsRef.current.length >= needed) {
        const collected = pendingAnchorsRef.current.slice();
        pendingAnchorsRef.current = [];
        setPendingCount(0);
        const container = containerRef.current;
        const removePending = persistAnchorEdits && container && !drawingsHiddenRef.current
          ? mountPendingDrawing(activeTool, collected, series, chart, container, hidePriceLabels, pendingDrawings.current)
          : undefined;
        if (persistAnchorEdits) {
          setActiveTool(null);
          manager.setActiveTool(null);
        }

        const request = {
          conid: conid!,
          kind: activeTool,
          anchors: collected.map<DrawingAnchor>(({ time, price }) => ({ time: time as number, price })),
        };
        void createDrawing.mutateAsync(request).then((created) => {
          if (managerRef.current !== manager) return;
          if (!persistAnchorEdits) {
            setActiveTool(null);
            manager.setActiveTool(null);
          }
          if (manager.getDrawing(String(created.id))) return;
          const instance = makeDrawingInstance(created, hidePriceLabels);
          if (instance) {
            instance.updateOptions({ visible: !drawingsHiddenRef.current });
            manager.addDrawing(instance);
            prevDataRef.current.set(String(created.id), JSON.stringify({ a: created.anchors, s: created.style }));
          }
        }, () => {}).finally(() => removePending?.());
      }
    };

    if (persistAnchorEdits && containerRef.current) {
      return listenForPlotClicks(chart, containerRef.current, ({ time, y }) =>
        handleClick({ time, point: { y } }));
    }
    chart.subscribeClick(handleClick);
    return () => {
      try { chart.unsubscribeClick(handleClick); } catch { /* chart gone */ }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTool, chart, series, conid, setActiveTool, candles, hidePriceLabels, persistAnchorEdits, containerRef]);

  // ── 4. Reflect external selection changes into the manager ─

  useEffect(() => {
    const manager = managerRef.current;
    if (!manager) return;
    if (selectedDrawingId == null) {
      manager.deselectAll();
    } else {
      manager.selectDrawing(String(selectedDrawingId));
    }
  }, [selectedDrawingId]);

  // ── 5. drawingsHidden toggle ────────────────────────────────

  useEffect(() => {
    const manager = managerRef.current;
    if (!manager) return;
    for (const drawing of [...manager.getAllDrawings(), ...pendingDrawings.current]) {
      drawing.updateOptions({ visible: !drawingsHidden });
    }
  }, [drawingsHidden]);

  // ── 6. Shift key tracking ───────────────────────────────────

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Shift") {
        shiftHeldRef.current = true;
        setShiftHeld(true);
      }
    };
    const onKeyUp = (e: KeyboardEvent) => {
      if (e.key === "Shift") {
        shiftHeldRef.current = false;
        setShiftHeld(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("keyup", onKeyUp);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("keyup", onKeyUp);
    };
  }, []);

  // ── 6b. Crosshair cursor when a drawing tool is active ────────

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    container.style.cursor = activeTool ? "crosshair" : "";
    return () => { container.style.cursor = ""; };
  }, [activeTool, containerRef]);

  // ── 7. Delete key handler ───────────────────────────────────
  //
  // Listens on window (not the chart container div) because the container
  // div is not focusable by default and would never receive keydown events.

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) return;
      if ((e.key === "Delete" || e.key === "Backspace") && selectedDrawingId != null) {
        e.preventDefault();
        deleteDrawing.mutate(selectedDrawingId);
        setSelectedDrawingId(null);
        setContextMenu(null);
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [selectedDrawingId, setSelectedDrawingId, deleteDrawing]);

  // ── 8. Right-click context menu ────────────────────────────

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const handleContextMenu = (e: MouseEvent) => {
      if (selectedDrawingId == null) return;
      e.preventDefault();
      const rect = container.getBoundingClientRect();
      setContextMenu({
        x: e.clientX - rect.left,
        y: e.clientY - rect.top,
      });
    };

    container.addEventListener("contextmenu", handleContextMenu);
    return () => container.removeEventListener("contextmenu", handleContextMenu);
  }, [containerRef, selectedDrawingId]);

  // ── Render ─────────────────────────────────────────────────

  const showSnap = shiftHeld && activeTool != null;

  if (!contextMenu && !activeTool) return null;

  return (
    <>
      {/* Draw-mode banner — visible whenever a tool is active.
          Shows the tool name, how many anchors still needed, and SNAP badge. */}
      {activeTool && (
        <div
          data-testid="draw-mode-banner"
          className="pointer-events-none absolute inset-x-0 top-0 z-40 flex justify-center py-1.5"
        >
          <div className="flex items-center gap-2 rounded-md border border-[var(--clr-cyan)]/30 bg-[var(--bg-1)]/90 px-3 py-1 shadow-[0_0_12px_var(--glow-cyan)] backdrop-blur-sm">
            <span className="font-mono text-[10px] font-semibold text-[var(--clr-cyan)]">
              {TOOL_LABELS[activeTool]}
            </span>
            <span className="h-3 w-px bg-[var(--border)]" />
            <span className="font-mono text-[10px] text-[var(--text-2)]">
              {pendingCount > 0
                ? `anchor ${pendingCount} / ${ANCHOR_COUNTS[activeTool]} placed`
                : ANCHOR_COUNTS[activeTool] === 1
                  ? "click once to place"
                  : `click ${ANCHOR_COUNTS[activeTool]}× to place`}
            </span>
            {showSnap && (
              <>
                <span className="h-3 w-px bg-[var(--border)]" />
                <span
                  data-testid="snap-indicator"
                  className="font-mono text-[9px] font-bold text-[var(--clr-cyan)]"
                >
                  SNAP
                </span>
              </>
            )}
          </div>
        </div>
      )}

      {/* Right-click context menu */}
      {contextMenu && selectedDrawingId != null && conid != null && (
        <DrawingContextMenu
          x={contextMenu.x}
          y={contextMenu.y}
          drawingId={selectedDrawingId}
          conid={conid}
          onClose={closeContextMenu}
        />
      )}
    </>
  );
}
