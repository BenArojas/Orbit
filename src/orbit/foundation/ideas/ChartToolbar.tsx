import { useEffect, useState, type KeyboardEvent } from "react";
import { Button } from "@ui-sdk/react/button";
import { Eye, EyeOff, Maximize, MousePointer2, Slash } from "lucide-react";
import type { IChartApi } from "lightweight-charts";
import { useDrawingsStore } from "@/store/drawings";
import type { useDeleteDrawing } from "@/hooks/useDrawings";

const tools = [
  { id: null, label: "Pointer", icon: <MousePointer2 size={15} aria-hidden="true" /> },
  { id: "horizontal_line", label: "Horizontal level", icon: <span className="horizontal-level-icon" aria-hidden="true" /> },
  { id: "trend_line", label: "Trend line", icon: <Slash size={15} aria-hidden="true" /> },
] as const;

const nativeFocusGroup = "focusGroup" in HTMLElement.prototype;

function moveToolbarFocus(event: KeyboardEvent<HTMLDivElement>) {
  const buttons = Array.from(event.currentTarget.querySelectorAll("button"));
  const index = buttons.indexOf(event.target as HTMLButtonElement);
  if (index < 0) return;
  const rtl = getComputedStyle(event.currentTarget).direction === "rtl";
  const step = event.key === "ArrowRight" ? (rtl ? -1 : 1) : event.key === "ArrowLeft" ? (rtl ? 1 : -1) : 0;
  const next = event.key === "Home" ? 0 : event.key === "End" ? buttons.length - 1
    : step ? (index + step + buttons.length) % buttons.length : null;
  if (next === null) return;
  event.preventDefault();
  buttons[next].focus();
}

export function ChartToolbar({ chart, remove }: { chart: IChartApi | null; remove: ReturnType<typeof useDeleteDrawing> }) {
  const tool = useDrawingsStore((state) => state.activeTool);
  const setTool = useDrawingsStore((state) => state.setActiveTool);
  const selected = useDrawingsStore((state) => state.selectedDrawingId);
  const hide = useDrawingsStore((state) => state.toggleDrawingsHidden);
  const hidden = useDrawingsStore((state) => state.drawingsHidden);
  const [focus, setFocus] = useState(0);
  useEffect(() => {
    if (!tool) return;
    const cancel = (event: globalThis.KeyboardEvent) => {
      if (!event.defaultPrevented && event.key === "Escape") setTool(null);
    };
    window.addEventListener("keydown", cancel);
    return () => window.removeEventListener("keydown", cancel);
  }, [tool, setTool]);
  const focusProps = (index: number) => nativeFocusGroup ? {} : { tabIndex: focus === index ? 0 : -1, onFocus: () => setFocus(index) };
  return <div className="ideas-row drawing-tools">
    <div className="chart-tool-bar" role="toolbar" aria-label="Chart tools"
      {...(nativeFocusGroup ? { focusgroup: "toolbar wrap" } : { onKeyDown: moveToolbarFocus })}>
      <div role="group" aria-label="Drawing tools">
        {tools.map(({ id, label, icon }, index) => <Button key={label} type="button"
          aria-label={label} title={label} aria-pressed={tool === id} {...focusProps(index)}
          onClick={() => setTool(tool === id ? null : id)}>{icon}{id && label}</Button>)}
      </div>
      <span className="chart-tool-separator" role="separator" aria-orientation="vertical" />
      <div role="group" aria-label="Chart view">
        <Button type="button" aria-label="Hide drawings" title={hidden ? "Show drawings" : "Hide drawings"}
          aria-pressed={hidden} {...focusProps(3)} onClick={hide}>
          {hidden ? <EyeOff size={16} aria-hidden="true" /> : <Eye size={16} aria-hidden="true" />}
        </Button>
        <Button type="button" aria-label="Fit chart" title="Fit chart" {...focusProps(4)}
          onClick={() => chart?.timeScale().fitContent()}><Maximize size={15} aria-hidden="true" /></Button>
      </div>
    </div>
    {selected !== null && !hidden && <Button type="button" onClick={() => remove.mutate(selected)} disabled={remove.isPending}>
      Delete drawing
    </Button>}
  </div>;
}
