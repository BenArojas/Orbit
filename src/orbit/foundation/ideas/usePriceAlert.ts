import { useMutation, useQueryClient } from "@tanstack/react-query";
import { parallaxApi } from "@/modules/parallax/api";
import type { Candidate } from "./api";

export type PriceAlertDirection = "crosses_above" | "crosses_below";

export function usePriceAlert(stock: Candidate, onCreated: () => void) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ direction, price }: { direction: PriceAlertDirection; price: string }) =>
      parallaxApi.createTriggerRule({
        name: `${stock.symbol} ${direction.replace(/_/g, " ")} ${price}`,
        enabled: true,
        timeframe: "5m",
        scan_interval_seconds: 60,
        watchlist_name: null,
        conid: stock.conid,
        symbol: stock.symbol,
        template_id: null,
        ibkr_mirror_target: null,
        conditions: [{ indicator: "close", condition: direction, threshold: Number(price) }],
      }),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["ideas", "alerts"] });
      onCreated();
    },
  });
}
