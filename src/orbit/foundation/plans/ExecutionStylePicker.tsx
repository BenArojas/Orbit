import { Picker } from "../components/Picker";
import { useFoundationPreferences } from "../preferences";
import type { ExecutionStyle } from "./api";

const STYLE_EXPLANATIONS: Record<ExecutionStyle, string> = {
  standard: "Standard limit order resting at your exact limit price.",
  adaptive_normal: "IBKR Adaptive (Normal): patiently works inside the bid/ask spread for a better fill.",
  adaptive_urgent: "IBKR Adaptive (Urgent): prioritizes a faster fill while still respecting your limit cap.",
  midprice: "IBKR MidPrice (stocks/ETFs only): pegs at the midpoint between bid and ask, never past your limit.",
};

export function ExecutionStylePicker({
  value,
  onChange,
  isOption = false,
}: {
  value: ExecutionStyle;
  onChange: (next: ExecutionStyle) => void;
  isOption?: boolean;
}) {
  const show = useFoundationPreferences((s) => s.showExecutionStyle);
  if (!show) return null;
  const items: { value: ExecutionStyle; label: string }[] = [
    { value: "standard", label: "Standard limit" },
    { value: "adaptive_normal", label: "Adaptive (Normal)" },
    { value: "adaptive_urgent", label: "Adaptive (Urgent)" },
    ...(isOption ? [] : [{ value: "midprice" as const, label: "MidPrice (Stocks)" }]),
  ];
  return (
    <div className="execution-style-picker">
      <Picker
        label="Execution style"
        value={value}
        onChange={onChange}
        groups={[{ items }]}
      />
      <p className="execution-style-note">{STYLE_EXPLANATIONS[value]}</p>
    </div>
  );
}
