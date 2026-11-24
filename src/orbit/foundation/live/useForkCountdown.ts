import { useEffect, type Dispatch, type SetStateAction, type MutableRefObject } from "react";
import type { LiveOrbitTrade } from "./api";

export function useForkCountdown(trade: LiveOrbitTrade, totalSec: number, firedRef: MutableRefObject<boolean>, intervalRef: MutableRefObject<ReturnType<typeof setInterval> | null>, setSecondsLeft: Dispatch<SetStateAction<number>>, submitChoice: (choice: "keep" | "stop_to_entry" | "exit", auto?: boolean) => void, stopTimer: () => void) {
  const fork = trade.target1_fork;
  useEffect(() => {
    setSecondsLeft(totalSec);
    firedRef.current = false;
  }, [trade.plan_id, fork?.target_price, totalSec]);

  useEffect(() => {
    if (!fork?.active) return;
    intervalRef.current = setInterval(() => {
      setSecondsLeft((prev) => {
        if (prev <= 1) {
          submitChoice("keep", true);
          return 0;
        }
        return prev - 1;
      });
    }, 1000);
    return stopTimer;
  }, [fork?.active, trade.plan_id]);

}
