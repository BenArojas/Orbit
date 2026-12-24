import type { BehavioralMemoryPreview, MemoryStat } from "@/types/agent";
import { useAgentRuntime } from "./useAgentRuntime";

const winRate = new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 2 });

function MemorySummary({ memory, levelLabel }: { memory: readonly MemoryStat[]; levelLabel: string }) {
  if (!memory.length) return <p>{levelLabel} is active. Closed-trade statistics will appear after your first closed trade.</p>;
  return <>
    <p>{levelLabel} is active. Orbit shares these closed-trade statistics with the Agent when you ask a question.</p>
    <div className="agent-memory">
      <table className="review-table" aria-label="Statistics shared with the Agent">
        <thead><tr>
          <th scope="col">Playbook</th><th scope="col">Trades</th><th scope="col">Wins</th>
          <th scope="col">Win rate</th><th scope="col">Average R</th>
        </tr></thead>
        <tbody>{memory.map(row => <tr key={row.playbook}>
          <th scope="row">{row.playbook}</th><td>{row.trades}</td><td>{row.wins}</td>
          <td>{winRate.format(Number(row.win_rate))}</td><td>{row.average_r} R</td>
        </tr>)}</tbody>
      </table>
    </div>
  </>;
}

function BehavioralGuardrails({ behavioral }: { behavioral: BehavioralMemoryPreview }) {
  const s = behavioral.session_guardrails;
  return (
    <div className="agent-memory">
      <p>
        Session guardrails today: {s.closed_today} closed · {s.consecutive_losses_today} consecutive loss(es)
        {s.net_realized_r_today ? ` · Net ${s.net_realized_r_today} R` : ""}
        {s.opening_30m_average_r ? ` · First 30m avg ${s.opening_30m_average_r} R` : ""}
        {s.midday_average_r ? ` · Midday avg ${s.midday_average_r} R` : ""}
      </p>
      {behavioral.posture_edges.length > 0 && (
        <table className="review-table" aria-label="Posture-sliced playbook edge">
          <thead><tr>
            <th scope="col">Playbook</th><th scope="col">Market stance</th><th scope="col">Trades</th>
            <th scope="col">Win rate</th><th scope="col">Average R</th>
          </tr></thead>
          <tbody>{behavioral.posture_edges.map(edge => (
            <tr key={`${edge.playbook}-${edge.posture}`}>
              <th scope="row">{edge.playbook}</th><td>{edge.posture}</td><td>{edge.trades}</td>
              <td>{winRate.format(Number(edge.win_rate))}</td><td>{edge.average_r} R</td>
            </tr>
          ))}</tbody>
        </table>
      )}
    </div>
  );
}

export function AgentMemory({
  memory,
  behavioralMemory,
}: {
  memory: readonly MemoryStat[] | null;
  behavioralMemory?: BehavioralMemoryPreview | null;
}) {
  const runtime = useAgentRuntime().data;
  const behavioral = behavioralMemory ?? runtime?.behavioral_memory ?? null;
  const levelLabel = behavioral ? "Behavioral edge & session guardrails" : "Playbook statistics";
  return <section className="foundation-card" data-agent-hidden=""><h2>Agent memory</h2>
    {memory === null ? <p>Level 0. No trade history or statistics are sent.</p> : (
      <>
        <MemorySummary memory={memory} levelLabel={levelLabel} />
        {behavioral && <BehavioralGuardrails behavioral={behavioral} />}
      </>
    )}
  </section>;
}
