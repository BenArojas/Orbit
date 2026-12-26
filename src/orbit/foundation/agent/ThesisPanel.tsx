import { useState } from "react";
import { Link } from "react-router-dom";
import { Textarea } from "@ui-sdk/react/textarea";
import { Paperclip, Sparkles } from "lucide-react";
import type { ThesisProposal } from "@/types/agent";
import type { ParsedThesis } from "@/types/agentThesis";
import { Picker } from "../components/Picker";
import { providerDisplay } from "./providerDisplay";
import { useAgentRuntime } from "./useAgentRuntime";
import { thesisFields, useThesis } from "./useThesis";
import "./agent.css";

type ThesisActions = ReturnType<typeof useThesis>;
const isStockSymbol = (value: string) => /^[A-Z][A-Z0-9.]{0,9}$/.test(value);

function ScreenshotInput({ symbol, inspect }: { symbol: string; inspect: ThesisActions["inspect"] }) {
  const [file, setFile] = useState<File | null>(null);
  const status = useAgentRuntime().data;
  const connected = status?.credential === "configured";
  const canInspect = connected && status.supports_images;
  const provider = providerDisplay[status?.settings.connection.provider ?? "openai"].name;
  const select = (next: File | null) => { setFile(next); inspect.reset(); };
  return <section className="agent-upload" data-agent-hidden="" aria-labelledby="chart-screenshot-label"
    onDragOver={(event) => event.preventDefault()}
    onDrop={(event) => { event.preventDefault(); if (!inspect.isPending) select(event.dataTransfer.files[0] ?? null); }}>
    <label htmlFor="chart-screenshot" id="chart-screenshot-label">Chart screenshot (optional)</label>
    <input id="chart-screenshot" type="file" accept="image/png,image/jpeg" disabled={inspect.isPending}
      onChange={(event) => select(event.target.files?.[0] ?? null)} />
    {file && <small>Selected: {file.name}</small>}
    <p>PNG or JPEG under 3 MB. “Send and check” sends it to {provider}.</p>
    <button type="button" disabled={!file || !canInspect || !isStockSymbol(symbol) || inspect.isPending}
      onClick={(event) => {
        if (file && status && event.nativeEvent.isTrusted) inspect.mutate({ symbol, file, connection: status.settings.connection });
      }}>{inspect.isPending ? "Checking…" : "Send and check screenshot"}</button>
    {!connected && <small>Screenshot reading needs a provider. You can build drafts from market data without it.</small>}
    {connected && !canInspect && <small>Screenshots are off for this model. You can still build drafts from market data.</small>}
    <div role="status">{inspect.data && <p>{inspect.data.message} Draft prices come from verified market data, not the image.</p>}</div>
    {inspect.error && <p role="alert">{inspect.error.message}</p>}
  </section>;
}

function ParsedThesisSummary({ parsed }: { parsed: ParsedThesis }) {
  const hasHints = Boolean(parsed.entry_idea || parsed.invalidation_idea || parsed.missing_pieces.length || parsed.warnings.length);
  if (!hasHints) return null;
  return (
    <div className="thesis-parse-summary" role="status" data-agent-hidden="">
      {(parsed.entry_idea || parsed.invalidation_idea) && (
        <p>{parsed.entry_idea ? `Entry idea: ${parsed.entry_idea}. ` : ""}{parsed.invalidation_idea ? `Invalidation: ${parsed.invalidation_idea}.` : ""}</p>
      )}
      {parsed.missing_pieces.length > 0 && <small>Still needed: {parsed.missing_pieces.join(" ")}</small>}
      {parsed.warnings.map((warning) => <p key={warning} role="alert">{warning}</p>)}
    </div>
  );
}

function ProposalReview({ proposal, accept }: { proposal: ThesisProposal; accept: ThesisActions["accept"] }) {
  const quote = proposal.market.quote;
  return <section data-agent-hidden=""><h3>Review the alternatives</h3>
    <p>{quote.entry_data_eligible ? `IBKR bid $${quote.bid} / ask $${quote.ask} (${quote.market_data_type}).` : "Fresh IBKR quote unavailable."}
      {" "}Typical RTH move: {proposal.market.typical_move ? `$${proposal.market.typical_move} (20-session average range)` : "unavailable"}.
      Premarket range: unavailable. Maximum risk: ${proposal.market.max_risk}. Daily loss limit: ${proposal.market.daily_loss_limit}.</p>
    <ul className="agent-alternatives">{proposal.alternatives.map(({ name, draft, sizing, contract, reason }) => <li key={name}>
      <strong>{name}{contract ? `: ${contract}` : ""}</strong>
      {draft && sizing ? <p>{sizing.quantity} {draft.instrument === "option" ? "contracts" : "shares"} at ${draft.entry}
        {draft.trigger ? ` (trigger $${draft.trigger})` : ""}{draft.stop ? `, stop $${draft.stop}` : ""}
        {draft.targets.length ? `, targets ${draft.targets.map((target) => `$${target}`).join(" / ")}` : ""}.
        {" "}Planned risk: ${sizing.planned_risk}.{draft.instrument === "option" ? " Long call, manual exit only." : ""}</p> : <p>{reason}</p>}
    </li>)}</ul>
    {proposal.proposal_id && !accept.data && <button type="button" disabled={accept.isPending}
      onClick={(event) => { if (proposal.proposal_id && event.nativeEvent.isTrusted) accept.mutate(proposal.proposal_id); }}>
      {accept.isPending ? "Saving…" : "Save available drafts"}</button>}
    {accept.error && <p role="alert">{accept.error.message}</p>}
    {accept.data && <p role="status">Saved {accept.data.items.length} drafts. Nothing was sent to IBKR. <Link to="/plans">Open Plans</Link>.</p>}
  </section>;
}

function ThesisNotesPane({ notes, onNotesChange, symbol, busy, parse, inspect, onBuildInDock }: {
  notes: string; onNotesChange: (v: string) => void; symbol: string; busy: boolean;
  parse: { pending: boolean; data?: ParsedThesis; run: () => void }; inspect: ThesisActions["inspect"];
  onBuildInDock?: () => void;
}) {
  const [showUpload, setShowUpload] = useState(false);
  return <div className="thesis-panel">
    <label htmlFor="idea-notes">Idea notes</label>
    <Textarea id="idea-notes" aria-label="Idea notes" value={notes} onValueChange={onNotesChange}
      placeholder="e.g. Swing NVDA pullback to 50d SMA, invalidation under 132, risk $250…" rows={4} />
    <div className="thesis-attach-row">
      <button type="button" className="thesis-attach-btn" disabled={!notes.trim() || busy} onClick={parse.run}>
        <Sparkles aria-hidden="true" size={15} />
        {parse.pending ? "Analyzing notes…" : "Analyze notes with Agent"}
      </button>
      {onBuildInDock && (
        <button type="button" className="thesis-attach-btn" disabled={!notes.trim() || busy} onClick={onBuildInDock}>
          Draft in AgentDock
        </button>
      )}
      <button type="button" className="thesis-attach-btn" aria-expanded={showUpload} onClick={() => setShowUpload((v) => !v)}>
        <Paperclip aria-hidden="true" size={15} />
        {showUpload ? "Hide chart screenshot" : "Attach chart screenshot"}
      </button>
    </div>
    {parse.data && <ParsedThesisSummary parsed={parse.data} />}
    {showUpload && <ScreenshotInput symbol={symbol} inspect={inspect} />}
  </div>;
}

export function ThesisPanel({ notes, onNotesChange, onBuildInDock }: {
  notes: string; onNotesChange: (notes: string) => void; onBuildInDock?: (notes: string, symbol?: string) => void;
}) {
  const [symbol, setSymbol] = useState("");
  const [risk, setRisk] = useState("");
  const [horizon, setHorizon] = useState<"intraday" | "swing">("intraday");
  const runtime = useAgentRuntime().data;
  const { inspect, parse, propose, accept } = useThesis();
  const busy = propose.isPending || accept.isPending || inspect.isPending || parse.isPending;
  const suggested = thesisFields(notes);
  const clearProposal = () => { propose.reset(); accept.reset(); };
  const analyzeNotes = () => {
    if (!notes.trim() || busy) return;
    parse.mutate({ notes, default_risk_budget: risk || undefined, connection: runtime?.settings.connection }, {
      onSuccess: (p) => { if (p.symbol) setSymbol(p.symbol); if (p.horizon) setHorizon(p.horizon); if (p.risk_budget) setRisk(p.risk_budget); inspect.reset(); clearProposal(); },
    });
  };
  const validSym = isStockSymbol(symbol) ? symbol : suggested.symbol;
  const buildInDock = onBuildInDock ? () => onBuildInDock(notes.trim(), validSym) : undefined;
  return <section className="foundation-card thesis-card agent-thesis" aria-label="Thesis">
    <header className="thesis-heading"><h2>Start from a thesis</h2><small>Notes stay on this device while Orbit is open.</small></header>
    <div className="thesis-grid">
      <ThesisNotesPane notes={notes} onNotesChange={onNotesChange} symbol={symbol} busy={busy}
        parse={{ pending: parse.isPending, data: parse.data, run: analyzeNotes }} inspect={inspect} onBuildInDock={buildInDock} />
      <ThesisSetup symbol={symbol} risk={risk} horizon={horizon} busy={busy} propose={propose} accept={accept}
        onSymbol={(v) => { setSymbol(v.toUpperCase()); inspect.reset(); clearProposal(); }}
        onRisk={(v) => { setRisk(v); clearProposal(); }} onHorizon={(v) => { setHorizon(v); clearProposal(); }}
        useNotes={suggested.symbol || suggested.risk ? () => { if (suggested.symbol) setSymbol(suggested.symbol); if (suggested.risk) setRisk(suggested.risk); inspect.reset(); clearProposal(); } : undefined} />
    </div>
    {propose.error && <p role="alert">{propose.error.message}</p>}
    {propose.data && <ProposalReview proposal={propose.data} accept={accept} />}
  </section>;
}

function ThesisSetup({ symbol, risk, horizon, busy, propose, accept, onSymbol, onRisk, onHorizon, useNotes }: {
  symbol: string; risk: string; horizon: "intraday" | "swing"; busy: boolean;
  propose: ThesisActions["propose"]; accept: ThesisActions["accept"];
  onSymbol: (value: string) => void; onRisk: (value: string) => void;
  onHorizon: (value: "intraday" | "swing") => void; useNotes?: () => void;
}) {
  return <form className="thesis-panel" onSubmit={(event) => {
    event.preventDefault();
    if (busy || !event.nativeEvent.isTrusted) return;
    accept.reset(); propose.mutate({ symbol, risk_budget: risk, horizon });
  }}>
    <h3>Draft setup</h3>
    <div className="thesis-fields">
      <label htmlFor="thesis-stock">Stock ticker<input id="thesis-stock" placeholder="e.g. NVDA" value={symbol} disabled={busy}
        maxLength={10} onChange={(event) => onSymbol(event.target.value)} /></label>
      <Picker label="Hold length" accessibleLabel="How long do you want to hold?" value={horizon} disabled={busy} onChange={onHorizon}
        groups={[{ items: [{ value: "intraday", label: "Just today" }, { value: "swing", label: "Several sessions" }] }]} />
      <label htmlFor="thesis-risk">Risk per alternative ($)<input id="thesis-risk" type="number" placeholder="250" required min="0.01"
        step="0.01" value={risk} disabled={busy} onChange={(event) => onRisk(event.target.value)} /></label>
    </div>
    <div className="thesis-submit">
      {useNotes && <button type="button" disabled={busy} onClick={useNotes}>Use ticker and risk from notes</button>}
      <button className="ideas-primary" type="submit" disabled={busy || !isStockSymbol(symbol) || !risk}>
        {propose.isPending ? "Building…" : "Build three alternatives"}
      </button>
    </div>
  </form>;
}
