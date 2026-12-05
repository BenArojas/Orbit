import { useQuery } from "@tanstack/react-query";
import { catalystsApi } from "@/services/catalystsApi";
import type { CatalystSnapshot } from "@/types/catalysts";
import { useFoundationPreferences } from "../preferences";

function earningsLabel(days: number): string {
  if (days === 0) return "Earnings today";
  if (days === 1) return "Earnings tomorrow";
  return `Earnings in ${days} days`;
}

function badgeTone(days: number | null): "danger" | "warn" | "info" | "muted" {
  if (days === null) return "muted";
  if (days <= 1) return "danger";
  if (days <= 5) return "warn";
  return "info";
}

export function CatalystBadge({
  conid,
  symbol,
  snapshot,
  compact = false,
}: {
  conid: number;
  symbol?: string;
  snapshot?: CatalystSnapshot | null;
  compact?: boolean;
}) {
  const proDetails = useFoundationPreferences((s) => s.proDetails);
  const query = useQuery({
    queryKey: ["catalyst", conid],
    queryFn: () => catalystsApi.get(conid, symbol),
    enabled: !snapshot && conid > 0,
    staleTime: 10 * 60_000,
    retry: false,
  });
  const data = snapshot ?? query.data;
  if (!data) return null;

  if (data.earnings_status === "available" && data.days_to_earnings !== null && data.days_to_earnings >= 0) {
    const tone = badgeTone(data.days_to_earnings);
    return (
      <span
        className="catalyst-badge"
        data-tone={tone}
        title={data.earnings_date ? `Earnings date: ${data.earnings_date} (${data.source})` : undefined}
      >
        {earningsLabel(data.days_to_earnings)}
      </span>
    );
  }
  if (!compact && data.dividend_status === "available" && data.days_to_dividend !== null && data.days_to_dividend >= 0 && data.days_to_dividend <= 10) {
    return (
      <span className="catalyst-badge" data-tone="info" title={`Ex-dividend: ${data.ex_dividend_date ?? ""}`}>
        {data.days_to_dividend === 0 ? "Ex-div today" : `Ex-div in ${data.days_to_dividend}d`}
      </span>
    );
  }
  if (proDetails && data.source === "unavailable") {
    return (
      <span className="catalyst-badge" data-tone="muted" title={data.note ?? "Catalyst data unavailable"}>
        Catalyst data unavailable
      </span>
    );
  }
  return null;
}
