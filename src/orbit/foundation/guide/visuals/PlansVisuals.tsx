export function StockSizingSvg() {
  return <svg viewBox="0 0 640 168" role="img" aria-label="Breakout candle levels showing trigger, entry limit, stop, targets, and floor risk sizing math">
    <rect x="16" y="12" width="388" height="144" rx="10" className="gv-box" />
    <line x1="36" y1="30" x2="386" y2="30" stroke="var(--up)" strokeWidth="1.25" strokeDasharray="4 3" />
    <text x="278" y="25" className="gv-mono">T2 $20.85</text>
    <line x1="36" y1="56" x2="386" y2="56" stroke="var(--up)" strokeWidth="1.5" />
    <text x="242" y="51" className="gv-mono">T1 $19.85 (50%)</text>
    <line x1="36" y1="84" x2="386" y2="84" stroke="var(--c30)" strokeWidth="2" />
    <text x="210" y="79" className="gv-mono">Trigger $18.85 · Lim $18.90</text>
    <line x1="36" y1="130" x2="386" y2="130" stroke="var(--down)" strokeWidth="2" />
    <text x="274" y="145" className="gv-mono">Stop $18.05</text>
    <rect x="64" y="104" width="14" height="22" rx="2" className="gv-down" />
    <rect x="94" y="96" width="14" height="24" rx="2" className="gv-up" />
    <rect x="124" y="88" width="14" height="22" rx="2" className="gv-up" />
    <rect x="154" y="76" width="14" height="28" rx="2" className="gv-up" />
    <path d="M 184 84 L 194 84 L 194 130 L 184 130" stroke="var(--warn)" strokeWidth="1.75" fill="none" />
    <text x="200" y="111" className="gv-mono">$0.85/sh risk</text>
    <rect x="418" y="12" width="206" height="144" rx="10" className="gv-box-raise" />
    <text x="432" y="36" className="gv-title">Python Decimal Sizing</text>
    <text x="432" y="60" className="gv-mono">Risk budget:  $500.00</text>
    <text x="432" y="80" className="gv-mono">Limit - Stop: $0.85</text>
    <line x1="432" y1="92" x2="608" y2="92" className="gv-muted" />
    <text x="432" y="114" className="gv-title">floor(500 / 0.85) = 588 sh</text>
    <text x="432" y="136" className="gv-sub">Immutable revision locked</text>
  </svg>;
}

export function WatchProximitySvg() {
  const zones = [
    { x: 16, w: 146, cls: "gv-box", label: "Waiting", desc: "Below trigger zone" },
    { x: 170, w: 146, cls: "gv-box-raise", label: "Near", desc: "Approaching trigger" },
    { x: 324, w: 146, cls: "gv-box-safe", label: "At entry", desc: "Inside limit · Eligible" },
    { x: 478, w: 146, cls: "gv-box-block", label: "Past limit", desc: "No chase · Locked" },
  ];
  return <svg viewBox="0 0 640 108" role="img" aria-label="Watch Price live proximity states from Waiting to Near, At entry, and Past limit blocked">
    {zones.map((z) => (
      <g key={z.label}>
        <rect x={z.x} y="16" width={z.w} height="60" rx="9" className={z.cls} />
        <text x={z.x + 12} y="40" className="gv-title">{z.label}</text>
        <text x={z.x + 12} y="59" className="gv-sub">{z.desc}</text>
      </g>
    ))}
    <text x="16" y="96" className="gv-sub">Live IBKR stream updates directly (no 15s polling); stale or disconnected feeds clear old quotes.</text>
  </svg>;
}

export function TrustedHoldSvg() {
  return <svg viewBox="0 0 640 132" role="img" aria-label="Send-time guardrails followed by 400 millisecond trusted human hold before IBKR paper submission">
    <rect x="16" y="16" width="184" height="66" rx="10" className="gv-box" />
    <text x="30" y="38" className="gv-title">1. Fresh Guardrails</text>
    <text x="30" y="56" className="gv-sub">RTH · Quote · Spread · Chase</text>
    <text x="30" y="71" className="gv-sub">Daily loss · Cooldown · BP</text>
    <path d="M 202 49 L 224 49 M 219 44 L 224 49 L 219 54" className="gv-arrow" />
    <rect x="226" y="16" width="186" height="66" rx="10" className="gv-box-hold" />
    <text x="240" y="39" className="gv-on10">2. Hold 400 ms</text>
    <text x="240" y="56" className="gv-on10" style={{ fontSize: "10px", fontWeight: 500 }}>Trusted mouse or Space</text>
    <rect x="240" y="64" width="154" height="8" rx="4" fill="rgba(0,0,0,0.18)" />
    <rect x="240" y="64" width="112" height="8" rx="4" fill="rgba(0,0,0,0.45)" />
    <path d="M 414 49 L 436 49 M 431 44 L 436 49 L 431 54" className="gv-arrow" />
    <rect x="438" y="16" width="186" height="66" rx="10" className="gv-box-safe" />
    <text x="452" y="38" className="gv-title">3. Paper Bracket Sent</text>
    <text x="452" y="56" className="gv-sub">Exact revision + orderRef</text>
    <text x="452" y="71" className="gv-sub">Idempotent · No duplicates</text>
    <text x="226" y="112" className="gv-sub">Release early, blur focus, edit revision, or synthetic event → hold cancels with 0 orders sent.</text>
  </svg>;
}
