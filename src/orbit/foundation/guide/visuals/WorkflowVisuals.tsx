export function WorkflowLoopSvg() {
  const stages = [
    { x: 16, name: "1. Ideas", note: "Posture · Charts · RS" },
    { x: 172, name: "2. Plans", note: "Risk size · Watch · Arm" },
    { x: 328, name: "3. Live", note: "Stops · Forks · Flatten" },
    { x: 484, name: "4. Review", note: "Stories · R · Memory" },
  ];
  return <svg viewBox="0 0 640 156" role="img" aria-label="Orbit four-stage workflow over Python sidecar and Paper Gate">
    {stages.map((stage, i) => (
      <g key={stage.name}>
        <rect x={stage.x} y="14" width="138" height="62" rx="10" className={i === 0 ? "gv-box-accent" : "gv-box"} />
        <text x={stage.x + 14} y="39" className={i === 0 ? "gv-on30" : "gv-title"}>{stage.name}</text>
        <text x={stage.x + 14} y="59" className={i === 0 ? "gv-on30-sub" : "gv-sub"}>{stage.note}</text>
        {i < 3 && <path d={`M ${stage.x + 140} 45 L ${stage.x + 154} 45 M ${stage.x + 149} 40 L ${stage.x + 154} 45 L ${stage.x + 149} 50`} className="gv-arrow" />}
      </g>
    ))}
    <rect x="16" y="96" width="406" height="44" rx="9" className="gv-box-raise" />
    <text x="32" y="116" className="gv-title">Local Python Sidecar + SQLite</text>
    <text x="32" y="131" className="gv-sub">Owns sizing math, indicators, guardrails, and durable trade records</text>
    <rect x="434" y="96" width="188" height="44" rx="9" className="gv-box-warn" />
    <text x="448" y="116" className="gv-title">Verified Account Gate</text>
    <text x="448" y="131" className="gv-mono">Paper DU* · Live U*</text>
  </svg>;
}

export function ReviewMemorySvg() {
  return <svg viewBox="0 0 640 148" role="img" aria-label="Durable SQLite log feeding trade stories, playbook stats, and Level 0 or Level 1 agent memory">
    <rect x="16" y="24" width="176" height="96" rx="10" className="gv-box-raise" />
    <text x="30" y="48" className="gv-title">SQLite Durable Log</text>
    <text x="30" y="68" className="gv-sub">• Executions (deduped ID)</text>
    <text x="30" y="85" className="gv-sub">• Commissions (counted 1x)</text>
    <text x="30" y="102" className="gv-sub">• Unmatched kept separate</text>
    <path d="M 194 72 L 218 72 M 213 67 L 218 72 L 213 77" className="gv-arrow" />
    <rect x="220" y="24" width="184" height="96" rx="10" className="gv-box" />
    <text x="234" y="48" className="gv-title">Review Screen</text>
    <text x="234" y="68" className="gv-sub">Chronological trade stories</text>
    <text x="234" y="86" className="gv-mono">Win rate · Avg R by style</text>
    <text x="234" y="104" className="gv-sub">Survives restart & reconnect</text>
    <path d="M 406 52 L 430 52 M 425 47 L 430 52 L 425 57" className="gv-arrow" />
    <path d="M 406 96 L 430 96 M 425 91 L 430 96 L 425 101" className="gv-arrow" />
    <rect x="432" y="24" width="192" height="44" rx="9" className="gv-box-safe" />
    <text x="446" y="44" className="gv-title">Level 1 Memory</text>
    <text x="446" y="59" className="gv-sub">Closed-trade stats only</text>
    <rect x="432" y="76" width="192" height="44" rx="9" className="gv-box" />
    <text x="446" y="96" className="gv-title">Level 0 Memory</text>
    <text x="446" y="111" className="gv-sub">Nothing sent (null payload)</text>
  </svg>;
}
