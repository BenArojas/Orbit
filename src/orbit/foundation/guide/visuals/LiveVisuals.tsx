export function StopRailSvg() {
  return <svg viewBox="0 0 640 152" role="img" aria-label="Stop rail comparing instant one-click tighten or lock-to-entry against guarded widen with reason and 400 ms hold">
    <rect x="16" y="16" width="608" height="44" rx="10" className="gv-box" />
    <line x1="48" y1="38" x2="592" y2="38" className="gv-muted" strokeWidth="3" />
    <circle cx="150" cy="38" r="7" className="gv-down" />
    <text x="118" y="26" className="gv-mono">Stop $18.05</text>
    <circle cx="330" cy="38" r="6" className="gv-c30" />
    <text x="294" y="26" className="gv-mono">Entry $18.85</text>
    <circle cx="486" cy="38" r="6" className="gv-up" />
    <text x="456" y="26" className="gv-mono">Price $19.40</text>
    <rect x="16" y="74" width="296" height="64" rx="10" className="gv-box-safe" />
    <text x="30" y="96" className="gv-title">Drag Right / Up · Risk-Reducing</text>
    <text x="30" y="114" className="gv-mono">T = Tighten   ·   L = Stop to Entry</text>
    <text x="30" y="129" className="gv-sub">Applies in 1 click · Works even while locked</text>
    <rect x="328" y="74" width="296" height="64" rx="10" className="gv-box-warn" />
    <text x="342" y="96" className="gv-title">Drag Left / Down · Risk-Adding (W)</text>
    <text x="342" y="114" className="gv-mono">Reason (≥8 chars) + Max-risk + 400ms Hold</text>
    <text x="342" y="129" className="gv-sub">Blocked if locked or over per-trade risk</text>
  </svg>;
}

export function LiveForkFlattenSvg() {
  return <svg viewBox="0 0 640 152" role="img" aria-label="Target 1 three-choice fork and Orbit-only Flatten scope keeping other holdings untouched">
    <rect x="16" y="14" width="300" height="124" rx="10" className="gv-box" />
    <text x="30" y="36" className="gv-title">Target 1 Hit (50% sold)</text>
    <rect x="30" y="48" width="272" height="24" rx="6" className="gv-box-raise" />
    <text x="40" y="64" className="gv-mono">1 · Keep plan (default after 45s)</text>
    <rect x="30" y="78" width="272" height="24" rx="6" className="gv-box-safe" />
    <text x="40" y="94" className="gv-mono">2 · Lock in profit (stop → entry)</text>
    <rect x="30" y="108" width="272" height="24" rx="6" className="gv-box" />
    <text x="40" y="124" className="gv-mono">3 · Exit remaining shares now</text>
    <rect x="332" y="14" width="292" height="124" rx="10" className="gv-box-raise" />
    <text x="346" y="36" className="gv-title">Flatten Orbit Trades (⇧F) Scope</text>
    <rect x="346" y="50" width="264" height="34" rx="7" className="gv-box-warn" />
    <text x="358" y="65" className="gv-mono">Orbit trades & armed entries</text>
    <text x="358" y="78" className="gv-sub">Closed / canceled immediately</text>
    <rect x="346" y="94" width="264" height="34" rx="7" className="gv-box-safe" />
    <text x="358" y="109" className="gv-mono">All other IBKR holdings</text>
    <text x="358" y="122" className="gv-sub">Untouched · Managed individually</text>
  </svg>;
}
