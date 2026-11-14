import { useCallback, useState } from "react";
import { Button } from "@ui-sdk/react/button";
import { Textarea } from "@ui-sdk/react/textarea";
import { toast } from "sonner";
import { RiskAddingButton, RiskReducingButton, useTradeShortcuts } from "./safety";
import { useFoundationPreferences } from "./preferences";

const adding = ["Arm", "Place", "Widen stop", "Remove protective stop"];
const reducing = ["Exit", "Tighten stop", "Stop to entry", "Keep plan", "Cancel unfilled shares", "Cancel armed order", "Cancel entry order", "Flatten Orbit trades"];

export function TestWorkspace({ live = false }: { live?: boolean }) {
  const [revision, setRevision] = useState(1);
  const [quote, setQuote] = useState(1);
  const [notes, setNotes] = useState("");
  const [actions, setActions] = useState<string[]>([]);
  const proDetails = useFoundationPreferences((state) => state.proDetails);
  const record = useCallback((action: string) => {
    setActions((values) => [...values, action]);
    toast.success(`Test: ${action}`, { description: "Recorded locally. No broker request." });
  }, []);
  useTradeShortcuts(record);
  return <div className="workspace-content">
    <div className="screen-heading"><h1>{live ? "Manage with a plan." : "A plan before a trade."}</h1>
      <p>{live ? "Your trade decisions will live here. Try the foundation controls below." : "Your entry, protection, and exits will come together here."}</p></div>
    <section className="foundation-card test-workspace" data-agent-hidden="">
      <div className="test-heading"><h2>Test action workspace</h2><span className="foundation-badge">No broker connection</span></div>
      <p>These controls record test events only. They do not create plans or orders.</p>
      <div className="test-revision"><span>Plan revision <output aria-label="Plan revision">{revision}</output></span>
        <Button onClick={() => setRevision((value) => value + 1)}>Revise test plan</Button>
        <Button onClick={() => setQuote((value) => value + 1)}>Change test price</Button></div>
      <label htmlFor="test-notes">Test plan notes</label>
      <Textarea id="test-notes" value={notes} onValueChange={(value) => { setNotes(value); setRevision((v) => v + 1); }} placeholder="Typing here suspends trade shortcuts" />
      <h3>Add risk</h3><p id="hold-help">Hold a button, Enter, or Space for 0.4 seconds. Releasing early, changing price, or editing the plan cancels the hold.</p>
      <div className="test-actions">{adding.map((label) => <RiskAddingButton key={label} label={label}
        revision={`${revision}:${quote}`} onAction={() => record(label)} />)}</div>
      <h3>Reduce risk or keep the plan</h3><p>One click or key. Exit <kbd>⇧E</kbd> · Flatten Orbit trades <kbd>⇧F</kbd>. Other holdings are excluded.</p>
      <div className="test-actions">{reducing.map((label) => <RiskReducingButton key={label} label={label} onAction={() => record(label)} />)}</div>
      {proDetails && <p>Revision token: <code>{revision}:{quote}</code>. This is test state, not an engine-authorized revision.</p>}
      <div className="test-log"><h3>Test events <output aria-label="Test action count">{actions.length}</output></h3>
        <ol aria-label="Test events" aria-live="polite">{actions.length === 0 ? <li>No test actions yet.</li> : actions.map((action, index) => <li key={index}>{action}</li>)}</ol></div>
    </section>
  </div>;
}
