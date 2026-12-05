import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { getReview, getTradeReplay, saveTradeJournal } from "@/services/reviewApi";
import type { TradeJournalUpdate } from "@/types/review";

export function useReview() {
  return useQuery({ queryKey: ["review"], queryFn: ({ signal }) => getReview(signal), retry: false });
}

export function useSaveTradeJournal() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ planId, body }: { planId: string; body: TradeJournalUpdate }) =>
      saveTradeJournal(planId, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["review"] });
    },
  });
}

export function useTradeReplay(planId: string | null) {
  return useQuery({
    queryKey: ["review-replay", planId],
    queryFn: ({ signal }) => getTradeReplay(planId!, signal),
    enabled: planId !== null,
    retry: false,
  });
}
