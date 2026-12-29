import { useEffect, useState, type FormEvent } from "react";
import type { CustomThemePayload } from "@/types/themes";

export interface CustomThemeInitialValues {
  id?: string;
  name: string;
  benchmark_symbol: string | null;
  symbols: string[];
}

interface CreateThemeModalProps {
  open: boolean;
  initial: CustomThemeInitialValues | null;
  saving: boolean;
  onClose: () => void;
  onSubmit: (payload: CustomThemePayload, editId?: string) => void;
}

function parseSymbols(raw: string): string[] {
  const seen = new Set<string>();
  return raw
    .split(/[\s,;]+/)
    .map((item) => item.trim().toUpperCase())
    .filter((item) => {
      if (!item || seen.has(item)) return false;
      seen.add(item);
      return true;
    });
}

function ModalFields({
  name,
  benchmark,
  symbolsText,
  onName,
  onBenchmark,
  onSymbols,
}: {
  name: string;
  benchmark: string;
  symbolsText: string;
  onName: (value: string) => void;
  onBenchmark: (value: string) => void;
  onSymbols: (value: string) => void;
}) {
  return (
    <>
      <label className="themes-field" htmlFor="custom-theme-name">
        Theme name
        <input
          id="custom-theme-name"
          type="text"
          value={name}
          placeholder="Optical Networking"
          onChange={(event) => onName(event.target.value)}
        />
      </label>
      <label className="themes-field" htmlFor="custom-theme-benchmark">
        Benchmark ETF (optional)
        <input
          id="custom-theme-benchmark"
          type="text"
          value={benchmark}
          placeholder="XLK"
          onChange={(event) => onBenchmark(event.target.value)}
        />
      </label>
      <label className="themes-field" htmlFor="custom-theme-symbols">
        Constituent tickers (comma or space separated)
        <input
          id="custom-theme-symbols"
          type="text"
          value={symbolsText}
          placeholder="COHR, LITE, CIEN, AAOI"
          onChange={(event) => onSymbols(event.target.value)}
        />
      </label>
    </>
  );
}

export function CreateThemeModal({
  open,
  initial,
  saving,
  onClose,
  onSubmit,
}: CreateThemeModalProps) {
  const [name, setName] = useState("");
  const [benchmark, setBenchmark] = useState("");
  const [symbolsText, setSymbolsText] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setName(initial?.name ?? "");
    setBenchmark(initial?.benchmark_symbol ?? "");
    setSymbolsText((initial?.symbols ?? []).join(", "));
    setError(null);
  }, [open, initial]);

  if (!open) return null;

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    const trimmedName = name.trim();
    const symbols = parseSymbols(symbolsText);
    if (!trimmedName) {
      setError("Enter a theme name.");
      return;
    }
    if (symbols.length === 0) {
      setError("Add at least one constituent ticker.");
      return;
    }
    const bench = benchmark.trim().toUpperCase();
    onSubmit(
      { name: trimmedName, benchmark_symbol: bench || null, symbols },
      initial?.id,
    );
  };

  return (
    <div className="themes-modal-backdrop" role="presentation" onClick={onClose}>
      <form
        className="themes-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="custom-theme-modal-title"
        onClick={(event) => event.stopPropagation()}
        onSubmit={handleSubmit}
      >
        <h2 id="custom-theme-modal-title">
          {initial?.id ? "Edit Custom Theme" : "Create Custom Theme"}
        </h2>
        <ModalFields
          name={name}
          benchmark={benchmark}
          symbolsText={symbolsText}
          onName={setName}
          onBenchmark={setBenchmark}
          onSymbols={setSymbolsText}
        />
        {error && <p className="themes-form-error" role="alert">{error}</p>}
        <div className="themes-modal-actions">
          <button type="button" className="themes-quiet-btn" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="themes-primary-btn" disabled={saving}>
            {saving ? "Saving…" : initial?.id ? "Save Changes" : "Create Theme"}
          </button>
        </div>
      </form>
    </div>
  );
}
