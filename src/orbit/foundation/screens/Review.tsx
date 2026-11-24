import { AgentMemory } from "../agent/AgentMemory";

export default function Review() {
  return <div className="workspace-content"><div className="screen-heading"><h1>Learn from the trade.</h1><p>Your decisions deserve a record.</p></div>
    <section className="foundation-card"><div className="foundation-empty"><span className="empty-orbit" aria-hidden="true">◎</span>
      <h2>Your trade journal starts here</h2><p>Review will use Orbit’s durable trade log. Results and playbook breakdowns arrive in the Review phase.</p>
    </div></section>
    <AgentMemory />
  </div>;
}
