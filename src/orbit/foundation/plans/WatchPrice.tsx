import { useQuery } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { planError, plansApi, type Plan } from "./api";

const names = { unavailable: "Price unavailable", past_limit: "Past your entry limit. Do not chase.",
  at_entry: "At your entry reference", near: "Near your entry reference", waiting: "Waiting for your entry reference" };

export function WatchPrice({ plan }: { plan: Plan }) {
  const quote = useQuery({ queryKey: ["watch-price", plan.id, plan.revision],
    queryFn: () => plansApi.watchStatus(plan), retry: false, refetchInterval: 15_000,
    refetchIntervalInBackground: false });
  const snapshot = quote.data;
  return <section className="plan-console" aria-label="Watch price">
    <h3>Watch price, never an order</h3>
    <div aria-live="polite">
      {quote.isError ? <p role="alert">{planError(quote.error)}</p> : snapshot ? <>
        <p>{names[snapshot.status]}{snapshot.distance != null && ` · distance $${snapshot.distance} (reference minus ask)`}</p>
        <p>Last check: {snapshot.checked_at} · {snapshot.market_data_type === "delayed" ? "Delayed" : snapshot.market_data_type} · {snapshot.quote.freshness} when checked</p>
        <p>Near means within ${snapshot.near_threshold} below ${snapshot.reference}, using your chase allowance. {snapshot.regular_hours ? "Regular session." : "Outside regular hours; entry is locked."}</p>
      </> : <p>Checking watch price…</p>}
    </div>
    <p>Checks every 15 seconds while this screen is visible. This is a past snapshot, not a live trigger or permission to place. No away notifications.</p>
    <Button disabled={quote.isFetching} onClick={() => void quote.refetch()}>Refresh watch price</Button>
  </section>;
}
