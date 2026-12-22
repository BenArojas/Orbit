import type { MemoryStat } from "@/types/agent";

const winRate = new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 2 });

function MemorySummary({ memory }: { memory: readonly MemoryStat[] }) {
  if (!memory.length) return <p>Level 1 is on. There are no closed-trade statistics to share yet.</p>;
  return <>
    <p>Level 1 is on. Orbit shares these closed-trade statistics with the Agent when you ask a question.</p>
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

export function AgentMemory({ memory }: { memory: readonly MemoryStat[] | null }) {
  return <section className="foundation-card" data-agent-hidden=""><h2>Agent memory</h2>
    {memory === null ? <p>Level 0. No trade history or statistics are sent.</p> : <MemorySummary memory={memory} />}
  </section>;
}
