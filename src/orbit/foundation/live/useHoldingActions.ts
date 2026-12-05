import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { liveApi, type WorkingOrder } from "./api";
import { LIVE_KEY } from "./liveKeys";

export function useHoldingActions(onProtected: () => void) {
  const client = useQueryClient();

  const closeHolding = useMutation({
    mutationFn: (conid: number) => liveApi.closeHolding(conid),
    onSuccess: async (res) => {
      toast.info(`Submitted market close for ${res.symbol}.`);
      await client.invalidateQueries({ queryKey: LIVE_KEY });
    },
  });

  const protectHolding = useMutation({
    mutationFn: ({ conid, stop }: { conid: number; stop: string }) => liveApi.protectHolding(conid, stop),
    onSuccess: async (res) => {
      toast.success(`Protective GTC stop placed on ${res.symbol} at $${res.stop_price}.`);
      onProtected();
      await client.invalidateQueries({ queryKey: LIVE_KEY });
    },
  });

  const cancelWorking = useMutation({
    mutationFn: ({ order, hold }: { order: WorkingOrder; hold: boolean }) =>
      liveApi.cancelWorkingOrder(order.order_id, hold),
    onSuccess: async (res) => {
      toast[res.kind === "protect" ? "warning" : "info"](
        res.kind === "protect" ? "Protective stop removed. This holding has no stop now." : "Working entry order canceled.",
      );
      await client.invalidateQueries({ queryKey: LIVE_KEY });
    },
  });

  const adoptHolding = useMutation({
    mutationFn: ({ conid, stop, target }: { conid: number; stop: string; target: string }) =>
      liveApi.adoptHolding(conid, { stop, targets: [target], horizon: "swing" }),
    onSuccess: async () => {
      toast.success("Holding adopted into Orbit with a protective stop.");
      onProtected();
      await client.invalidateQueries({ queryKey: LIVE_KEY });
    },
  });

  return { closeHolding, protectHolding, adoptHolding, cancelWorking };
}
