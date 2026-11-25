import type { MemoryStat } from "@/types/agent";

const percent = new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 2 });

export function PlaybookResults({ playbooks }: { playbooks: readonly MemoryStat[] }) {
  return <section className="foundation-card" aria-label="Results by playbook">
    <h2>Results by playbook</h2>
    <p>Only verified closed trades with planned risk count.</p>
    {!playbooks.length ? <p>No verified closed trades yet.</p> : <table className="review-playbooks">
      <thead><tr><th scope="col">Playbook</th><th scope="col">Trades</th><th scope="col">Win rate</th><th scope="col">Average R</th></tr></thead>
      <tbody>{playbooks.map((row) => <tr key={row.playbook}>
        <th scope="row">{row.playbook}</th><td>{row.trades}</td><td>{percent.format(Number(row.win_rate))}</td><td>{row.average_r} R</td>
      </tr>)}</tbody>
    </table>}
  </section>;
}
