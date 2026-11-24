import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { liveApi } from "./api";
import { LIVE_KEY } from "./liveKeys";

export function useLiveActions() {
  const client = useQueryClient();

  const flattenOrbit = useMutation({
    mutationFn: liveApi.flattenOrbit,
    onSuccess: async (res) => {
      toast.info(
        `Flattened Orbit trades (${res.exited_trades.length} exited, ${res.canceled_armed.length} armed canceled). ${res.untouched_holdings_count} other holding(s) untouched.`,
      );
      await client.invalidateQueries({ queryKey: LIVE_KEY });
    },
  });

  const quickTighten = useMutation({
    mutationFn: (planId: string) => liveApi.tighten(planId),
    onSuccess: async (res) => { toast.success(`Stop tightened to $${res.new_stop}.`); await client.invalidateQueries({ queryKey: LIVE_KEY }); },
  });
  const quickLock = useMutation({
    mutationFn: (planId: string) => liveApi.stopToEntry(planId),
    onSuccess: async (res) => { toast.success(`Stop moved to entry ($${res.new_stop}).`); await client.invalidateQueries({ queryKey: LIVE_KEY }); },
  });
  const quickExit = useMutation({
    mutationFn: (planId: string) => liveApi.exitTrade(planId),
    onSuccess: async (res) => { toast.info(`Exited ${res.quantity} at market.`); await client.invalidateQueries({ queryKey: LIVE_KEY }); },
  });
  const quickCancelRest = useMutation({
    mutationFn: (planId: string) => liveApi.cancelRemainder(planId),
    onSuccess: async () => { toast.info("Canceled unfilled shares."); await client.invalidateQueries({ queryKey: LIVE_KEY }); },
  });

  return { flattenOrbit, quickTighten, quickLock, quickExit, quickCancelRest };
}
