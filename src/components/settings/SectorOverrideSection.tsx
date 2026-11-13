import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { sidecarRequest } from "@/lib/sidecarClient";

const SETTING_KEY = "orbit.sector_etf_overrides";

function toText(overrides: Record<string, string>): string {
  return Object.entries(overrides)
    .map(([symbol, etf]) => `${symbol}=${etf}`)
    .join("\n");
}

function parse(text: string): Record<string, string> | null {
  const overrides: Record<string, string> = {};
  for (const chunk of text.split(/[\n,;]+/)) {
    const pair = chunk.trim();
    if (!pair) continue;
    const match = pair.match(/^([A-Za-z][A-Za-z.]{0,9})\s*=\s*([A-Za-z][A-Za-z.]{0,9})$/);
    if (!match) return null;
    overrides[match[1].toUpperCase()] = match[2].toUpperCase();
  }
  return overrides;
}

export default function SectorOverrideSection() {
  const client = useQueryClient();
  const settings = useQuery({
    queryKey: ["settings"],
    queryFn: () => sidecarRequest<Record<string, string>>("GET", "/settings"),
  });
  const [draft, setDraft] = useState<string | null>(null);
  useEffect(() => {
    if (settings.data && draft === null) {
      try {
        setDraft(toText(JSON.parse(settings.data[SETTING_KEY] ?? "{}")));
      } catch {
        setDraft("");
      }
    }
  }, [settings.data, draft]);
  const save = useMutation({
    mutationFn: (overrides: Record<string, string>) =>
      sidecarRequest("PUT", `/settings/${encodeURIComponent(SETTING_KEY)}`, {
        value: JSON.stringify(overrides),
      }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["settings"] }),
  });
  const parsed = draft === null ? null : parse(draft);
  const invalid = draft !== null && parsed === null;
  return (
    <div className="min-w-0 space-y-3 pb-4 text-xs text-[var(--text-2)]">
      <p>
        Orbit derives a sector ETF from IBKR's classification. Add one
        <code className="px-1">SYMBOL=ETF</code> pair per line to override it;
        the override wins everywhere the sector ETF is used. Example:
        <code className="px-1">IREN=WGMI</code>.
      </p>
      <textarea
        value={draft ?? ""}
        onChange={(event) => setDraft(event.target.value)}
        aria-label="Sector ETF overrides"
        rows={3}
        className="w-full resize-y rounded-md border border-border bg-transparent px-2 py-1.5 font-mono text-[var(--text-1)]"
      />
      <button
        type="button"
        disabled={parsed === null || save.isPending}
        onClick={() => parsed && save.mutate(parsed)}
        className="rounded-md border border-border px-3 py-1.5 disabled:cursor-not-allowed disabled:opacity-50"
      >
        {save.isPending ? "Saving…" : "Save overrides"}
      </button>
      {invalid && (
        <p role="alert" className="text-[var(--clr-red)]">
          Use one SYMBOL=ETF pair per line, tickers only.
        </p>
      )}
      {save.isSuccess && !invalid && <p role="status" className="text-[var(--clr-green)]">Overrides saved.</p>}
      {save.error && (
        <p role="alert" className="break-words text-[var(--clr-red)]">
          {save.error instanceof Error ? save.error.message : "Could not save overrides."}
        </p>
      )}
    </div>
  );
}
