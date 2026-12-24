import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type PointerEvent as ReactPointerEvent,
} from "react";
import { useFoundationPreferences } from "../preferences";
import { DOCK_WIDTH_BOUNDS, clampDockWidth } from "./domain/dockBentoMetrics";

export interface AgentDockResizeControls {
  width: number;
  isDragging: boolean;
  onPointerDown: (event: ReactPointerEvent<HTMLElement>) => void;
  onKeyDown: (event: ReactKeyboardEvent<HTMLElement>) => void;
  onDoubleClick: () => void;
}

type DragSession = { pointerId: number; startX: number; startWidth: number };

function usePointerDragEffect(
  isDragging: boolean,
  disabled: boolean,
  dragRef: React.RefObject<DragSession | null>,
  commitWidth: (next: number) => void,
  stopDragging: () => void,
) {
  useEffect(() => {
    if (!isDragging || disabled) return;
    let frame: number | null = null;
    const onMove = (event: PointerEvent) => {
      const drag = dragRef.current;
      if (!drag || event.pointerId !== drag.pointerId) return;
      const next = clampDockWidth(drag.startWidth + (drag.startX - event.clientX));
      if (frame !== null) window.cancelAnimationFrame(frame);
      frame = window.requestAnimationFrame(() => commitWidth(next));
    };
    const onEnd = (event: PointerEvent) => {
      if (dragRef.current && event.pointerId === dragRef.current.pointerId) stopDragging();
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onEnd);
    window.addEventListener("pointercancel", onEnd);
    return () => {
      if (frame !== null) window.cancelAnimationFrame(frame);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onEnd);
      window.removeEventListener("pointercancel", onEnd);
    };
  }, [commitWidth, disabled, dragRef, isDragging, stopDragging]);
}

export function useAgentDockResize(disabled = false): AgentDockResizeControls {
  const storedWidth = useFoundationPreferences((state) => state.agentDockWidth);
  const setPreference = useFoundationPreferences((state) => state.set);
  const width = clampDockWidth(storedWidth);
  const [isDragging, setIsDragging] = useState(false);
  const dragRef = useRef<DragSession | null>(null);
  const commitWidth = useCallback((next: number) => setPreference({ agentDockWidth: clampDockWidth(next) }), [setPreference]);
  const stopDragging = useCallback(() => { dragRef.current = null; setIsDragging(false); }, []);

  usePointerDragEffect(isDragging, disabled, dragRef, commitWidth, stopDragging);

  const onPointerDown = useCallback((event: ReactPointerEvent<HTMLElement>) => {
    if (disabled || !event.isPrimary || event.button !== 0) return;
    event.preventDefault();
    event.currentTarget.setPointerCapture?.(event.pointerId);
    dragRef.current = { pointerId: event.pointerId, startX: event.clientX, startWidth: width };
    setIsDragging(true);
  }, [disabled, width]);

  const onKeyDown = useCallback((event: ReactKeyboardEvent<HTMLElement>) => {
    if (disabled) return;
    const map: Record<string, number> = {
      ArrowLeft: width + DOCK_WIDTH_BOUNDS.step,
      ArrowRight: width - DOCK_WIDTH_BOUNDS.step,
      Home: DOCK_WIDTH_BOUNDS.min,
      End: DOCK_WIDTH_BOUNDS.max,
    };
    if (event.key in map) { event.preventDefault(); commitWidth(map[event.key]); }
  }, [commitWidth, disabled, width]);

  const onDoubleClick = useCallback(() => { if (!disabled) commitWidth(DOCK_WIDTH_BOUNDS.defaultWidth); }, [commitWidth, disabled]);
  return { width, isDragging, onPointerDown, onKeyDown, onDoubleClick };
}
