import { Picker } from "../components/Picker";
import type { OptionIntentRequest } from "@/types/optionsCopilot";

const DIRECTIONS = [{
  items: [
    { value: "up", label: "Up" }, { value: "down", label: "Down" },
    { value: "breakout", label: "Breakout" }, { value: "bounce", label: "Bounce at level" },
  ],
}] as const;
const TIMEFRAMES = [{
  items: [
    { value: "today", label: "Today / Scalp" }, { value: "days", label: "Days / Swing" }, { value: "weeks", label: "Weeks" },
  ],
}] as const;

type Direction = OptionIntentRequest["direction"];
type Timeframe = OptionIntentRequest["timeframe"];

export function CopilotMainFields({ symbol, direction, timeframe, riskBudget, onSymbol, onDirection, onTimeframe, onRiskBudget }: {
  symbol: string; direction: Direction; timeframe: Timeframe; riskBudget: string;
  onSymbol: (value: string) => void; onDirection: (value: Direction) => void;
  onTimeframe: (value: Timeframe) => void; onRiskBudget: (value: string) => void;
}) {
  return <div className="copilot-row-main">
    <label className="copilot-field"><span>Ticker (Stock or Index)</span>
      <input aria-label="Copilot ticker" placeholder="SPX, XSP, SPY, NVDA" value={symbol}
        onChange={(e) => onSymbol(e.target.value.toUpperCase())} /></label>
    <Picker label="Direction" accessibleLabel="Copilot direction" value={direction} groups={DIRECTIONS} onChange={onDirection} />
    <Picker label="Timeframe" accessibleLabel="Copilot timeframe" value={timeframe} groups={TIMEFRAMES} onChange={onTimeframe} />
    <label className="copilot-field"><span>Max dollar risk ($)</span>
      <input aria-label="Copilot max risk" inputMode="decimal" placeholder="500" value={riskBudget} onChange={(e) => onRiskBudget(e.target.value)} /></label>
  </div>;
}

export function CopilotLevelFields({ triggerLevel, targetLevel, stopLevel, onTrigger, onTarget, onStop }: {
  triggerLevel: string; targetLevel: string; stopLevel: string;
  onTrigger: (value: string) => void; onTarget: (value: string) => void; onStop: (value: string) => void;
}) {
  return <div className="copilot-levels-box">
    <span className="copilot-section-label">Key price levels (optional, leave blank to auto-detect)</span>
    <div className="copilot-row-levels">
      <label className="copilot-field"><span>Trigger level</span>
        <input inputMode="decimal" placeholder="Auto from spot" value={triggerLevel} onChange={(e) => onTrigger(e.target.value)} /></label>
      <label className="copilot-field"><span>Target level</span>
        <input inputMode="decimal" placeholder="Auto from expected move" value={targetLevel} onChange={(e) => onTarget(e.target.value)} /></label>
      <label className="copilot-field"><span>Stop alert level</span>
        <input inputMode="decimal" placeholder="Optional alert price" value={stopLevel} onChange={(e) => onStop(e.target.value)} /></label>
    </div>
  </div>;
}
