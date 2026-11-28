import type { MemoryStat } from "@/types/agent";

const percent = new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 2 });

export function PlaybookResults({ playbooks }: { playbooks: readonly MemoryStat[] }) {
  return <section className="foundation-card review-sheet" aria-label="Results by playbook">
    <header className="review-sheet-header"><h2>Results by playbook</h2><span>Verified closed trades with planned risk</span></header>
    <table className="review-table" aria-label="Playbook results">
      <thead><tr><th scope="col">Playbook</th><th scope="col">Trades</th><th scope="col">Win rate</th><th scope="col">Average R</th></tr></thead>
      <tbody>{playbooks.map((row) => <tr key={row.playbook}>
        <th scope="row">{row.playbook}</th><td>{row.trades}</td><td>{percent.format(Number(row.win_rate))}</td><td>{row.average_r} R</td>
      </tr>)}</tbody>
    </table>
  </section>;
}
