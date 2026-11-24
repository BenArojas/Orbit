import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { agentApi } from "@/services/agentApi";
import type { CheckIn, Choice, ProviderSelection } from "@/types/agent";
import { RiskReducingButton } from "../safety";
import { useLiveActions } from "../live/useLiveActions";
import { useAgentRuntime } from "./useAgentRuntime";

const eventNames: Record<CheckIn["kind"], string> = {
  fill: "Entry filled", target: "Target filled", near_stop: "Price is near the stop",
  volume: "Volume rose", checkpoint: "Intraday checkpoint",
};
const choices: Record<Choice, string> = {
  keep_plan: "Keep plan", stop_to_entry: "Move stop to entry", exit_now: "Exit now",
  cancel_remainder: "Cancel unfilled shares",
};
const dismissed = new Map<string, number>();

function dismiss(item: CheckIn) {
  for (const [id, until] of dismissed) if (until <= Date.now()) dismissed.delete(id);
  dismissed.set(item.id, Date.parse(item.expires_at));
}

function CheckInCard({ item }: { item: CheckIn }) {
  const [closed, close] = useState(() => (dismissed.get(item.id) ?? 0) > Date.now());
  const [expired, expire] = useState(false);
  const actions = useLiveActions();
  const status = useAgentRuntime().data;
  const explain = useMutation({ mutationFn: (connection: ProviderSelection) =>
    agentApi.turn("Explain this check-in and its choices.", connection, item.id) });
  const operations = { stop_to_entry: actions.quickLock, exit_now: actions.quickExit, cancel_remainder: actions.quickCancelRest };
  const busy = Object.values(operations).some((operation) => operation.isPending);
  const error = Object.values(operations).find((operation) => operation.error)?.error;
  function closeCard() { dismiss(item); close(true); }
  useEffect(() => {
    const timer = setTimeout(() => expire(true), Math.max(0, Date.parse(item.expires_at) - Date.now()));
    return () => clearTimeout(timer);
  }, [item.expires_at]);
  if (closed || expired) return null;
  return <article className="foundation-card" data-agent-hidden=""><h3>{item.symbol}: {eventNames[item.kind]}</h3>
    <p>Keep plan is the default. When this check-in expires, nothing is sent to IBKR.</p>
    {item.use_live_fork ? <p>Use the Target 1 choices on the trade card below.</p> : <div className="ideas-row">{item.choices.map((choice) => <RiskReducingButton key={choice} label={choices[choice]} disabled={busy}
      onAction={() => {
        if (Date.now() >= Date.parse(item.expires_at)) { expire(true); return; }
        if (choice === "keep_plan") closeCard();
        else operations[choice].mutate(item.plan_id, { onSuccess: closeCard });
      }} />)}</div>}
    {error && <p role="alert">{error.message}</p>}
    {status?.credential === "configured" && <button type="button" disabled={explain.isPending} onClick={(event) => {
      if (event.nativeEvent.isTrusted) explain.mutate(status.settings.connection);
    }}>Ask the agent to explain</button>}
    <div role="status">{explain.data?.content ?? (explain.error ? "Agent unavailable. You can still use Live." : "")}</div>
  </article>;
}

export function AgentCheckIns({ active }: { active: boolean }) {
  const { data } = useQuery({ queryKey: ["agent", "check-ins"], queryFn: ({ signal }) => agentApi.checkins(signal),
    enabled: active, retry: false, refetchInterval: 4000 });
  if (!active || !data?.items.length) return null;
  return <section className="agent-checkins" aria-label="Live check-ins">
    <h2>Live check-ins</h2>
    {data.items.map((item) => <CheckInCard key={item.id} item={item} />)}
  </section>;
}
