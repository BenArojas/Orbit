import { useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { liveApi, type LiveOrbitTrade } from "./api";
import { LIVE_KEY } from "./liveKeys";
import { useForkCountdown } from "./useForkCountdown";
import { useForkKeys } from "./useForkKeys";

export function useTargetFork(trade: LiveOrbitTrade) {
  const fork = trade.target1_fork;
  const client = useQueryClient();
  const totalSec = fork?.default_seconds ?? 45;
  const [secondsLeft, setSecondsLeft] = useState(totalSec);
  const firedRef = useRef(false);
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const stopTimer = () => {
    if (intervalRef.current) {
      clearInterval(intervalRef.current);
      intervalRef.current = null;
    }
  };

  const choose = useMutation({
    mutationFn: ({ choice, auto }: { choice: "keep" | "stop_to_entry" | "exit"; auto?: boolean }) =>
      liveApi.resolveFork(trade.plan_id, choice, Boolean(auto)),
    onSuccess: async (_res, vars) => {
      const label = vars.choice === "keep" ? "Kept plan" : vars.choice === "stop_to_entry" ? "Stop moved to entry" : "Exited remaining shares";
      toast.success(label);
      await client.invalidateQueries({ queryKey: LIVE_KEY });
    },
    onError: () => {
      firedRef.current = false;
    },
  });

  const submitChoice = (choice: "keep" | "stop_to_entry" | "exit", auto = false) => {
    if (firedRef.current) return;
    firedRef.current = true;
    stopTimer();
    choose.mutate({ choice, auto });
  };

  useForkCountdown(trade, totalSec, firedRef, intervalRef, setSecondsLeft, submitChoice, stopTimer);
  useForkKeys(trade, submitChoice);
  return { fork, totalSec, secondsLeft, choose, submitChoice };
}
