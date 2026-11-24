import { useEffect, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { plansApi, type OrderState, type Plan } from "./api";
import { makeIdempotencyKey } from "./idempotencyKey";
import { PLANS_KEY } from "./planKeys";

export function usePlanSubmission(plan: Plan) {
  const client = useQueryClient();
  const [liveState, setLiveState] = useState<OrderState | undefined>(plan.order_state);
  useEffect(() => { setLiveState(plan.order_state); }, [plan.order_state]);
  const attemptKey = useRef<string | null>(null);

  const preview = useMutation({
    mutationFn: () => plansApi.preview(plan),
    onSuccess: (data) => {
      attemptKey.current = makeIdempotencyKey(plan, data.checked_at);
      if (data.order_state) setLiveState(data.order_state);
    },
  });
  const submit = useMutation({
    mutationFn: () => {
      const idem = attemptKey.current ?? makeIdempotencyKey(plan, preview.data?.checked_at);
      attemptKey.current = idem;
      return plansApi.submit(plan, idem);
    },
    onSuccess: (result) => {
      setLiveState(result.order_state);
      void client.invalidateQueries({ queryKey: PLANS_KEY });
    },
    onError: () => {
      void client.invalidateQueries({ queryKey: PLANS_KEY });
    },
  });
  const watch = useMutation({ mutationFn: () => plansApi.revise(plan, { ...plan.draft, watching: !plan.draft.watching }),
    onSuccess: () => client.invalidateQueries({ queryKey: PLANS_KEY }) });
  return { liveState, setLiveState, preview, submit, watch };
}
