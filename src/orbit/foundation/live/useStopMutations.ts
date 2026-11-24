import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { liveApi } from "./api";
import { LIVE_KEY } from "./liveKeys";

export function useStopMutations(planId: string) {
  const client = useQueryClient();

  const tighten = useMutation({
    mutationFn: (newStop?: string) => liveApi.tighten(planId, newStop),
    onSuccess: async (res) => {
      toast.success(`Stop tightened to $${res.new_stop}.`);
      await client.invalidateQueries({ queryKey: LIVE_KEY });
    },
  });
  const lockStop = useMutation({
    mutationFn: () => liveApi.stopToEntry(planId),
    onSuccess: async (res) => {
      toast.success(`Stop moved to entry ($${res.new_stop}).`);
      await client.invalidateQueries({ queryKey: LIVE_KEY });
    },
  });

  return { tighten, lockStop };
}
