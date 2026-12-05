import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useLocation } from "react-router-dom";
import { useFoundationPreferences } from "../preferences";

const narrow = "(max-width: 1050px)";
const isNarrow = () => window.matchMedia?.(narrow).matches ?? false;

function watchWidth(notify: () => void) {
  const query = window.matchMedia?.(narrow);
  query?.addEventListener("change", notify);
  return () => query?.removeEventListener("change", notify);
}

export function useAgentDockLayout() {
  const pinned = useFoundationPreferences((state) => state.agentPinned);
  const setPreferences = useFoundationPreferences((state) => state.set);
  const [open, setOpen] = useState(pinned);
  const overlay = useSyncExternalStore(watchWidth, isNarrow, () => false);
  const { pathname } = useLocation();
  const route = useRef(pathname);
  const trigger = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (route.current !== pathname && !pinned) setOpen(false);
    route.current = pathname;
  }, [pathname, pinned]);

  const restoreFocus = useCallback(() => trigger.current?.focus(), []);

  function close() {
    setOpen(false);
    if (pinned) setPreferences({ agentPinned: false });
    if (!overlay) requestAnimationFrame(restoreFocus);
  }

  return {
    open, overlay, pinned, trigger, close, restoreFocus,
    openDock: () => setOpen(true),
    toggle: () => open ? close() : setOpen(true),
    togglePin: () => setPreferences({ agentPinned: !pinned }),
  };
}
