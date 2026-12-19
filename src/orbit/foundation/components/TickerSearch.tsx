import { useId, useState, type FormEvent } from "react";
import { ArrowRight, Search } from "lucide-react";
import { useTickerSearch } from "../ideas/useTickerSearch";
import { errorText, type Candidate } from "../ideas/api";
import "./workspaceControls.css";

export function TickerSearch({ label, candidates = [], onSelect }: {
  label: string;
  candidates?: readonly Candidate[];
  onSelect: (stock: Candidate) => void;
}) {
  const id = useId();
  const [input, setInput] = useState("");
  const resolve = useTickerSearch();
  const ticker = input.trim().toUpperCase();
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!ticker || resolve.isPending) return;
    const matches = candidates.filter((stock) => stock.symbol === ticker);
    if (matches.length === 1) {
      onSelect(matches[0]);
      setInput("");
    } else resolve.mutate(ticker, { onSuccess: (stock) => { setInput(""); onSelect(stock); } });
  }
  return <div role="search" className="ticker-search" aria-label={label}>
    <form onSubmit={submit} aria-busy={resolve.isPending}>
      <div className="ticker-search-field">
        <Search aria-hidden="true" size={16} />
        <label className="sr-only" htmlFor={id}>{label}</label>
        <input id={id} name="ticker" value={input} placeholder={label} list={id + "-tickers"}
          maxLength={30} required readOnly={resolve.isPending} autoComplete="off" spellCheck={false}
          autoCorrect="off" autoCapitalize="characters" enterKeyHint="search"
          aria-describedby={resolve.isError ? id + "-error" : undefined}
          onChange={(event) => { setInput(event.target.value); resolve.reset(); }} />
        <button type="submit" disabled={resolve.isPending} aria-label="Find ticker"><ArrowRight aria-hidden="true" size={16} /></button>
        <datalist id={id + "-tickers"}>{candidates.map((stock) =>
          <option key={stock.conid} value={stock.symbol} label={stock.name ?? stock.symbol} />
        )}</datalist>
      </div>
      {resolve.isPending && <span role="status" className="sr-only">Finding ticker…</span>}
      {resolve.isError && <p role="alert" id={id + "-error"}>{errorText(resolve.error)}</p>}
    </form>
  </div>;
}
