import { DOCK_WIDTH_BOUNDS } from "../domain/dockBentoMetrics";
import type { AgentDockResizeControls } from "../useAgentDockResize";

export interface AgentDockResizeHandleProps {
  resize: AgentDockResizeControls;
}

export function AgentDockResizeHandle({ resize }: AgentDockResizeHandleProps) {
  return (
    <div
      role="separator"
      aria-label="Resize Orbit Agent panel"
      aria-orientation="vertical"
      aria-valuemin={DOCK_WIDTH_BOUNDS.min}
      aria-valuemax={DOCK_WIDTH_BOUNDS.max}
      aria-valuenow={resize.width}
      tabIndex={0}
      className="agent-dock-resize-handle"
      data-dragging={resize.isDragging}
      title="Drag to resize · Double-click to reset"
      onPointerDown={resize.onPointerDown}
      onKeyDown={resize.onKeyDown}
      onDoubleClick={resize.onDoubleClick}
    />
  );
}
