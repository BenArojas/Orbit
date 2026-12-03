export function AgentBoundarySvg() {
  return <svg viewBox="0 0 640 162" role="img" aria-label="Agent trust boundary separating screenshot transcription and read-only market quotes from blocked order controls and Keychain">
    <rect x="16" y="16" width="366" height="130" rx="10" className="gv-box" />
    <text x="30" y="38" className="gv-title">Allowed: Decision Support & Drafts Only</text>
    <rect x="30" y="50" width="154" height="38" rx="7" className="gv-box-raise" />
    <text x="40" y="66" className="gv-mono">Screenshot / Chat</text>
    <text x="40" y="80" className="gv-sub">Model transcribes only</text>
    <path d="M 186 69 L 208 69 M 203 64 L 208 69 L 203 74" className="gv-arrow" />
    <rect x="210" y="50" width="158" height="38" rx="7" className="gv-box-safe" />
    <text x="220" y="66" className="gv-mono">Python Verifies</text>
    <text x="220" y="80" className="gv-sub">Age ≤ 1 bar · Live bid/ask</text>
    <rect x="30" y="98" width="338" height="36" rx="7" className="gv-box-raise" />
    <text x="42" y="114" className="gv-mono">Separate MCP Listener (Bearer Auth)</text>
    <text x="42" y="127" className="gv-sub">Exposes read-only market_quote · Drafts require human save</text>
    <line x1="402" y1="14" x2="402" y2="148" stroke="var(--down)" strokeWidth="2.5" strokeDasharray="6 4" />
    <rect x="420" y="16" width="204" height="130" rx="10" className="gv-box-block" />
    <text x="434" y="38" className="gv-title">Hard Wall: Blocked</text>
    <text x="434" y="62" className="gv-sub">✕ Place / modify / cancel orders</text>
    <text x="434" y="82" className="gv-sub">✕ Edit guardrails or playbooks</text>
    <text x="434" y="102" className="gv-sub">✕ Read Keychain or session token</text>
    <text x="434" y="122" className="gv-sub">✕ Holdings (off by default)</text>
  </svg>;
}
