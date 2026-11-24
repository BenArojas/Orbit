import { useMutation, useQueryClient } from "@tanstack/react-query";
import { plansApi, type Plan, type OrderState } from "./api";
import { PLANS_KEY } from "./planKeys";

export function useOrderStatusActions(plan: Plan, onUpdate: (next: OrderState) => void) {
  const client = useQueryClient();
  const refresh = useMutation({
    mutationFn: () => plansApi.orderStatus(plan),
    onSuccess: (next) => {
      onUpdate(next);
      void client.invalidateQueries({ queryKey: PLANS_KEY });
    },
  });
  const cancel = useMutation({
    mutationFn: () => plansApi.cancelEntry(plan),
    onSuccess: (result) => {
      onUpdate(result.order_state);
      void client.invalidateQueries({ queryKey: PLANS_KEY });
    },
  });

  return { refresh, cancel };
}
