import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { sidecarRequest } from "@/lib/sidecarClient";

type ImportResult = { id: string; name: string; row_count: number };

export default function WatchlistImportSection() {
  const client = useQueryClient();
  const [name, setName] = useState("");
  const [tickers, setTickers] = useState("");
  const importList = useMutation({
    mutationFn: () =>
      sidecarRequest<ImportResult>("POST", "/watchlist/import-tickers", {
        name,
        tickers: tickers.split(/[\s,;]+/).filter(Boolean),
      }),
    onSuccess: async () => {
      setName("");
      setTickers("");
      await client.invalidateQueries({ queryKey: ["watchlists"] });
    },
  });
  const canSubmit = name.trim().length > 0 && tickers.trim().length > 0 && !importList.isPending;
  return (
    <div className="min-w-0 space-y-3 pb-4 text-xs text-[var(--text-2)]">
      <p>
        Watchlists live in Orbit. Create one from ticker symbols separated by
        spaces, commas, or new lines. Each symbol must resolve to exactly one
        US stock through IB Gateway, or the whole import is rejected and
        nothing is created.
      </p>
      <input
        type="text"
        value={name}
        onChange={(event) => setName(event.target.value)}
        placeholder="Watchlist name"
        aria-label="Watchlist name"
        className="w-full rounded-md border border-border bg-transparent px-2 py-1.5 text-[var(--text-1)]"
      />
      <textarea
        value={tickers}
        onChange={(event) => setTickers(event.target.value)}
        placeholder={"AAPL NVDA IREN"}
        aria-label="Ticker symbols"
        rows={4}
        className="w-full resize-y rounded-md border border-border bg-transparent px-2 py-1.5 font-mono text-[var(--text-1)]"
      />
      <button
        type="button"
        disabled={!canSubmit}
        onClick={() => importList.mutate()}
        className="rounded-md border border-border px-3 py-1.5 disabled:cursor-not-allowed disabled:opacity-50"
      >
        {importList.isPending ? "Importing…" : "Create watchlist"}
      </button>
      {importList.data && (
        <p role="status" className="text-[var(--clr-green)]">
          Created “{importList.data.name}” with {importList.data.row_count} symbols.
        </p>
      )}
      {importList.error && (
        <p role="alert" className="break-words text-[var(--clr-red)]">
          {importList.error instanceof Error ? importList.error.message : "Import failed. No list was created."}
        </p>
      )}
    </div>
  );
}
