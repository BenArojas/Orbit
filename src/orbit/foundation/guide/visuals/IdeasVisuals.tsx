export function IdeasPipelineSvg() {
  return <svg viewBox="0 0 640 156" role="img" aria-label="Market posture filters playbooks into Ideas setups and live candle charts">
    <rect x="16" y="16" width="182" height="122" rx="10" className="gv-box" />
    <text x="30" y="38" className="gv-title">1. Market Posture</text>
    <rect x="30" y="50" width="154" height="22" rx="5" className="gv-box-safe" />
    <text x="40" y="65" className="gv-mono">Healthy · All on</text>
    <rect x="30" y="78" width="154" height="22" rx="5" className="gv-box-warn" />
    <text x="40" y="93" className="gv-mono">Selective · Leaders</text>
    <rect x="30" y="106" width="154" height="22" rx="5" className="gv-box-block" />
    <text x="40" y="121" className="gv-mono">Defensive · Caution</text>
    <path d="M 200 78 L 222 78 M 217 73 L 222 78 L 217 83" className="gv-arrow" />
    <rect x="224" y="16" width="190" height="122" rx="10" className="gv-box" />
    <text x="238" y="38" className="gv-title">2. Playbook Evidence</text>
    <text x="238" y="60" className="gv-sub">• Active setups shown first</text>
    <text x="238" y="79" className="gv-sub">• Off-posture tucked below</text>
    <text x="238" y="98" className="gv-sub">• Rule-by-rule pass / fail</text>
    <text x="238" y="118" className="gv-mono">Tune RS / thresholds live</text>
    <path d="M 416 78 L 438 78 M 433 73 L 438 78 L 433 83" className="gv-arrow" />
    <rect x="440" y="16" width="184" height="122" rx="10" className="gv-box-raise" />
    <text x="454" y="38" className="gv-title">3. Live Charts & Alerts</text>
    <rect x="462" y="84" width="12" height="28" rx="2" className="gv-up" />
    <rect x="484" y="72" width="12" height="26" rx="2" className="gv-down" />
    <rect x="506" y="60" width="12" height="34" rx="2" className="gv-up" />
    <rect x="528" y="50" width="12" height="28" rx="2" className="gv-up" />
    <path d="M 456 96 Q 500 84 550 62" stroke="var(--c30)" strokeWidth="2" fill="none" />
    <line x1="454" y1="54" x2="608" y2="54" stroke="var(--warn)" strokeWidth="1.25" strokeDasharray="4 3" />
    <text x="552" y="50" className="gv-mono">Alert</text>
    <text x="454" y="128" className="gv-sub">1m–1M · Live RTH stream</text>
  </svg>;
}

export function CompareRsSvg() {
  return <svg viewBox="0 0 640 152" role="img" aria-label="Compare chart showing stock outperforming SPY and sector ETF with RS line making an early new high">
    <rect x="16" y="14" width="406" height="124" rx="10" className="gv-box" />
    <line x1="34" y1="112" x2="404" y2="112" className="gv-muted" />
    <line x1="34" y1="74" x2="404" y2="74" className="gv-dash" />
    <path d="M 36 106 L 106 98 L 180 100 L 254 88 L 328 84 L 398 78" stroke="var(--ink3)" strokeWidth="2" fill="none" />
    <path d="M 36 106 L 106 94 L 180 86 L 254 74 L 328 60 L 398 42" stroke="var(--up)" strokeWidth="2.5" fill="none" />
    <path d="M 36 108 L 106 90 L 180 76 L 254 58 L 328 40 L 398 28" stroke="var(--c30)" strokeWidth="2" strokeDasharray="5 3" fill="none" />
    <circle cx="398" cy="28" r="4.5" className="gv-c30" />
    <text x="314" y="27" className="gv-mono">RS new high</text>
    <text x="342" y="54" className="gv-mono">Stock +14%</text>
    <text x="352" y="92" className="gv-sub">SPY +6%</text>
    <rect x="436" y="14" width="188" height="124" rx="10" className="gv-box-raise" />
    <text x="450" y="38" className="gv-title">Verdict & Coverage</text>
    <rect x="450" y="48" width="160" height="24" rx="6" className="gv-box-safe" />
    <text x="462" y="64" className="gv-mono">Leading +8 pts vs SMH</text>
    <text x="450" y="92" className="gv-sub">• 1M / 3M / 6M / 1Y returns</text>
    <text x="450" y="109" className="gv-sub">• Intraday session RS</text>
    <text x="450" y="126" className="gv-sub">• Missing sector = honest gap</text>
  </svg>;
}
