import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Button } from "@ui-sdk/react/button";
import { Textarea } from "@ui-sdk/react/textarea";

export default function Ideas() {
  const [notes, setNotes] = useState("");
  const navigate = useNavigate();
  return <div className="workspace-content">
    <div className="screen-heading"><h1>What’s your idea?</h1><p>Start with a thesis. Build a plan, manage it, and learn from the result.</p></div>
    <div className="ideas-grid">
      <section className="foundation-card thesis-card"><h2>Start from a thesis</h2>
        <label htmlFor="idea-notes">Idea notes</label>
        <Textarea id="idea-notes" aria-label="Idea notes" value={notes} onValueChange={setNotes}
          placeholder="What caught your attention? What would change your mind?" rows={6} />
        <p>Notes stay in this workspace. Plan creation and market data arrive in the next phases.</p>
        <Button onClick={() => navigate("/plans")}>Explore the plan workspace</Button>
      </section>
      <section className="foundation-card"><h2>Your candidate pool</h2>
        <div className="foundation-empty"><span className="empty-orbit" aria-hidden="true">◎</span><h3>A place for your next idea</h3><p>Leaders, local watchlists, and playbook setups arrive with Ideas and charts.</p></div>
        <div className="card-footnote">Market data unavailable in this foundation view.</div>
      </section>
    </div>
  </div>;
}
