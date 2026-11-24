import { useEffect } from "react";
import { isTyping } from "../safety";
import type { LiveOrbitTrade } from "./api";

export function useForkKeys(trade: LiveOrbitTrade, submitChoice: (choice: "keep" | "stop_to_entry" | "exit", auto?: boolean) => void) {
  const fork = trade.target1_fork;
  useEffect(() => {
    if (!fork?.active) return;
    const onKey = (event: KeyboardEvent) => {
      if (!event.isTrusted || event.repeat || event.isComposing || isTyping(event) || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
      if (event.key === "1") { event.preventDefault(); submitChoice("keep"); }
      else if (event.key === "2" && fork.can_move_stop_to_entry) { event.preventDefault(); submitChoice("stop_to_entry"); }
      else if (event.key === "3" && trade.can_exit) { event.preventDefault(); submitChoice("exit"); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [fork?.active, fork?.can_move_stop_to_entry, trade.can_exit]);

}
