import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { liveApi, type LiveOrbitTrade } from "./api";
import { LIVE_KEY } from "./liveKeys";

export function useWidenStop({ trade, newStop, settledStop, reason, close }: {
  trade: LiveOrbitTrade;
  newStop: string;
  settledStop: string;
  reason: string;
  close: () => void;
}) {
  const client = useQueryClient();
  const currentStop = Number(trade.current_stop ?? "0");

  const preview = useQuery({
    queryKey: ["widen-preview", trade.plan_id, trade.current_stop, settledStop],
    queryFn: () => liveApi.widenPreview(trade.plan_id, settledStop),
    enabled: !!settledStop && Number(settledStop) > 0 && Number(settledStop) < currentStop,
    retry: false,
  });

  const widen = useMutation({
    mutationFn: () => liveApi.widen(trade.plan_id, {
      new_stop: newStop,
      expected_stop: trade.current_stop ?? "",
      reason: reason.trim(),
    }),
    onSuccess: async (res) => {
      toast.warning(`Stop widened to $${res.new_stop}.`);
      await client.invalidateQueries({ queryKey: LIVE_KEY });
      close();
    },
  });

  const reasonReady = reason.trim().length >= 8;
  const canHold = newStop === settledStop && preview.isSuccess && preview.data.allowed && reasonReady && !widen.isPending;

  return { preview, widen, reasonReady, canHold };
}
