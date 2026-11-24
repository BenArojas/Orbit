import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { plansApi } from "../plans/api";
import { liveApi, type LiveOrbitTrade } from "./api";
import { LIVE_KEY } from "./liveKeys";

export function useExitMutations(trade: LiveOrbitTrade) {
  const client = useQueryClient();

  const exitTrade = useMutation({
    mutationFn: () => liveApi.exitTrade(trade.plan_id),
    onSuccess: async (res) => {
      toast.info(`Market exit submitted for ${res.quantity} ${trade.symbol}.`);
      await client.invalidateQueries({ queryKey: LIVE_KEY });
    },
  });
  const cancelRemainder = useMutation({
    mutationFn: () => liveApi.cancelRemainder(trade.plan_id),
    onSuccess: async () => {
      toast.info(`Canceled unfilled remainder on ${trade.symbol}.`);
      await client.invalidateQueries({ queryKey: LIVE_KEY });
    },
  });
  const cancelArmed = useMutation({
    mutationFn: () => plansApi.cancelEntry({ id: trade.plan_id, revision: trade.revision, draft: {} as never, created_at: "" }),
    onSuccess: async () => {
      toast.info(`Canceled armed entry on ${trade.symbol}.`);
      await client.invalidateQueries({ queryKey: LIVE_KEY });
    },
  });

  return { exitTrade, cancelRemainder, cancelArmed };
}
