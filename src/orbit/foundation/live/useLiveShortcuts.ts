import { useCallback, useEffect, type Dispatch, type SetStateAction } from "react";
import { isTyping, useTradeShortcuts } from "../safety";
import type { LiveOrbitTrade, LiveSnapshot } from "./api";
import type { useLiveActions } from "./useLiveActions";

export interface WidenState {
  planId: string;
  prefill?: string;
}

export function useLiveShortcuts({ snapshot, primaryTrade, actions, setWidenState }: {
  snapshot: LiveSnapshot | undefined;
  primaryTrade: LiveOrbitTrade | undefined;
  actions: ReturnType<typeof useLiveActions>;
  setWidenState: Dispatch<SetStateAction<WidenState | null>>;
}) {
  const { flattenOrbit, quickTighten, quickLock, quickExit, quickCancelRest } = actions;

  // Shift+E (exit primary Orbit trade) and Shift+F (Orbit-only Flatten all).
  const onChord = useCallback((action: string) => {
    if (!snapshot?.connected) return;
    if (action === "Exit" && primaryTrade?.can_exit) quickExit.mutate(primaryTrade.plan_id);
    if (action === "Flatten Orbit trades") flattenOrbit.mutate();
  }, [snapshot?.connected, primaryTrade, quickExit, flattenOrbit]);
  useTradeShortcuts(onChord);

  // Single-key trade shortcuts: T (tighten), L (stop to entry), W (inline widen), C (cancel remainder).
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (!event.isTrusted || event.repeat || event.isComposing || isTyping(event)
          || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
      if (!primaryTrade) return;
      const key = event.key.toLowerCase();
      if (key === "t" && primaryTrade.can_tighten) { event.preventDefault(); quickTighten.mutate(primaryTrade.plan_id); }
      else if (key === "l" && primaryTrade.can_stop_to_entry) { event.preventDefault(); quickLock.mutate(primaryTrade.plan_id); }
      else if (key === "w" && primaryTrade.can_modify_stop && primaryTrade.can_widen) {
        event.preventDefault();
        setWidenState((cur) => cur?.planId === primaryTrade.plan_id ? null : { planId: primaryTrade.plan_id });
      } else if (key === "c" && primaryTrade.partial_fill?.can_cancel_remainder) {
        event.preventDefault();
        quickCancelRest.mutate(primaryTrade.plan_id);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [primaryTrade, quickTighten, quickLock, quickCancelRest]);
}
