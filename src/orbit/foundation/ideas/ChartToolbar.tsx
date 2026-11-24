import { Button } from "@ui-sdk/react/button";
import type { IChartApi } from "lightweight-charts";
import { useDrawingsStore } from "@/store/drawings";
import { useDeleteDrawing } from "@/hooks/useDrawings";

export function ChartToolbar({ chart, remove }: { chart: IChartApi | null; remove: ReturnType<typeof useDeleteDrawing> }) {
  const tool = useDrawingsStore((state) => state.activeTool);
  const setTool = useDrawingsStore((state) => state.setActiveTool);
  const selected = useDrawingsStore((state) => state.selectedDrawingId);
  const hide = useDrawingsStore((state) => state.toggleDrawingsHidden);
  const hidden = useDrawingsStore((state) => state.drawingsHidden);
  return <div className="ideas-row drawing-tools" aria-label="Chart tools">
    {([null, "horizontal_line", "trend_line", "ray", "rectangle"] as const).map((id, i) => <Button key={id ?? "pointer"} aria-pressed={tool === id} onClick={() => setTool(tool === id ? null : id)}>{["Pointer", "Horizontal level", "Trend line", "Ray", "Rectangle"][i]}</Button>)}
    <Button onClick={hide} aria-pressed={hidden}>{hidden ? "Show drawings" : "Hide drawings"}</Button>
    <Button disabled={!selected || remove.isPending} onClick={() => { if (selected) remove.mutate(selected); }}>Delete selected drawing</Button>
    <Button onClick={() => chart?.timeScale().fitContent()}>Fit chart</Button></div>;
}
