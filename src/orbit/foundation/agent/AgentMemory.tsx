import { useAgentRuntime } from "./useAgentRuntime";

export function AgentMemory() {
  const { data, error } = useAgentRuntime();
  return <section className="foundation-card" data-agent-hidden=""><h2>Agent memory</h2>
    {error && <p>Memory preview unavailable.</p>}
    {data?.memory === null && <p>Level 0. No trade history or statistics are sent.</p>}
    {data?.memory && <><p>Level 1. These closed-trade statistics are the historical memory sent with chat requests.</p>
      {data.memory.length ? <pre className="agent-memory" tabIndex={0} role="region" aria-label="Exact memory payload"><code>
        {JSON.stringify({ closed_trade_statistics: data.memory }, null, 2)}
      </code></pre> : <p>No verified closed trades. The statistics list is empty.</p>}</>}
    {!data && !error && <p role="status">Checking memory settings…</p>}
  </section>;
}
