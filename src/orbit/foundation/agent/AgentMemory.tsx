import type { MemoryStat } from "@/types/agent";

export function AgentMemory({ memory }: { memory: readonly MemoryStat[] | null }) {
  return <section className="foundation-card" data-agent-hidden=""><h2>Agent memory</h2>
    {memory === null ? <p>Level 0. No trade history or statistics are sent.</p> : <>
      <p>Level 1. These closed-trade statistics are the historical memory sent with chat requests.</p>
      <pre className="agent-memory" tabIndex={0} role="region" aria-label="Exact memory payload"><code>
        {JSON.stringify({ closed_trade_statistics: memory }, null, 2)}
      </code></pre>
    </>}
  </section>;
}
