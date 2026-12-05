import { useQuery } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { liveApi } from "../live/api";
import { TermHint } from "../components/TermHint";

const R_PRESETS = [
  { label: "0.25R", pct: 0.0025, note: "0.25% of account" },
  { label: "0.5R", pct: 0.005, note: "0.5% of account" },
  { label: "1R", pct: 0.01, note: "1.0% of account" },
] as const;

export function RiskPresetsBar({ onSelect }: { onSelect: (budget: string) => void }) {
  const live = useQuery({
    queryKey: ["live", "snapshot"],
    queryFn: liveApi.snapshot,
    staleTime: 60_000,
    retry: false,
  });
  const netLiq = Number(live.data?.account_summary?.account_value ?? "");
  if (!Number.isFinite(netLiq) || netLiq <= 0) return null;

  return (
    <div className="risk-presets-bar" role="group" aria-label="Account risk presets">
      <span>Size by <TermHint term="net_liq" />:</span>
      {R_PRESETS.map((preset) => {
        const dollars = Math.max(1, Math.round(netLiq * preset.pct));
        return (
          <Button
            key={preset.label}
            type="button"
            title={`${preset.note} ($${dollars.toLocaleString()})`}
            onClick={() => onSelect(String(dollars))}
          >
            {preset.label} (${dollars})
          </Button>
        );
      })}
    </div>
  );
}
