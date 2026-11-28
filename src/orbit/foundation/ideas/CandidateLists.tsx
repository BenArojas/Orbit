import { useId, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { Picker } from "../components/Picker";
import { parallaxApi } from "@/modules/parallax/api";
import { errorText, ideasApi, type Candidate, type CandidatePool } from "./api";

type OpenCandidate = (name: Candidate, compare?: boolean) => void;

export function CandidateLists({ pool, open }: { pool: CandidatePool; open: OpenCandidate }) {
  const id = useId();
  const [list, setList] = useState("");
  const [importing, setImporting] = useState(false);
  const client = useQueryClient();
  const selected = pool.watchlists.find((item) => item.id === list) ?? pool.watchlists[0];
  const rows = selected ? pool.items.filter((item) => item.lists.includes(selected.id)) : [];
  const showImport = !selected || importing;

  return <section className="foundation-card watchlist-workspace">
    <header className="watchlist-heading"><h2>{selected ? "Local watchlists" : "No watchlists yet"}</h2>
      {selected && <div className="watchlist-controls">
        <Picker label="Watchlist" accessibleLabel="Local watchlist" value={selected.id} onChange={setList}
          groups={[{ items: pool.watchlists.map((item) => ({ value: item.id, label: item.name })) }]} />
        <Button className="ideas-primary" type="button" aria-expanded={showImport} aria-controls={id}
          onClick={() => setImporting((value) => !value)}>Import watchlist</Button>
      </div>}
    </header>
    <div className="watchlist-import-reveal" id={id} data-open={showImport} inert={!showImport}>
      <div>
        <WatchlistImport onCreated={async (newList) => {
          setList(newList);
          await client.invalidateQueries({ queryKey: ["ideas", "candidates"] });
          setImporting(false);
        }} />
      </div>
    </div>
    {selected && <WatchlistRows key={selected.id} list={selected.id} rows={rows} open={open} />}
  </section>;
}

function WatchlistRows({ list, rows, open }: { list: string; rows: Candidate[]; open: OpenCandidate }) {
  const [removeList, setRemoveList] = useState(false);
  const client = useQueryClient();
  const mutate = useMutation({
    mutationFn: async (action: "delete" | number) => {
      if (action === "delete") await parallaxApi.deleteWatchlist(list);
      else await parallaxApi.watchlistRemoveInstrument(list, action);
    },
    onSuccess: () => client.invalidateQueries({ queryKey: ["ideas", "candidates"] }),
  });
  return <div>
    <div className="candidate-list">{rows.map((item) => <article className="candidate-row" key={item.conid}>
      <div><strong>{item.symbol}</strong>{item.name && <p>{item.name}</p>}</div>
      <div className="ideas-row"><Button onClick={() => open(item)}>Chart {item.symbol}</Button>
        <Button onClick={() => open(item, true)}>Compare {item.symbol}</Button>
        <Button disabled={mutate.isPending} onClick={() => mutate.mutate(item.conid)}>Remove {item.symbol}</Button></div>
    </article>)}</div>
    {!rows.length && <p>No symbols in this list.</p>}
    <div className="watchlist-footer ideas-row">{removeList ? <>
      <span>Delete this list and its membership?</span>
      <Button disabled={mutate.isPending} onClick={() => mutate.mutate("delete")}>Confirm delete list</Button>
      <Button onClick={() => setRemoveList(false)}>Keep list</Button>
    </> : <Button onClick={() => setRemoveList(true)}>Delete list</Button>}</div>
    {mutate.error && <p role="alert">{errorText(mutate.error)}</p>}
  </div>;
}

function WatchlistImport({ onCreated }: { onCreated: (list: string) => Promise<void> }) {
  const [name, setName] = useState("");
  const [input, setInput] = useState("");
  const symbols = [...new Set(input.toUpperCase().split(/[\s,;]+/).filter(Boolean))];
  const save = useMutation({
    mutationFn: () => ideasApi.importList(name.trim(), symbols),
    onSuccess: async (list) => { await onCreated(list.id); setName(""); setInput(""); },
  });
  return <form className="watchlist-import" onSubmit={(event) => {
    event.preventDefault(); if (!save.isPending && name.trim() && symbols.length && symbols.length <= 200) save.mutate();
  }}>
    <div className="watchlist-import-fields"><h3>Import a watchlist</h3>
      <label>List name<input value={name} required maxLength={100} onChange={(event) => setName(event.target.value)} /></label>
      <label>Tickers<textarea aria-label="Watchlist tickers" value={input} required rows={2}
        onChange={(event) => setInput(event.target.value)} placeholder="NVDA, MSFT, IREN" /></label>
      {save.error && <p role="alert">{errorText(save.error)}</p>}
      <Button type="submit" className="ideas-primary" disabled={save.isPending || !symbols.length || symbols.length > 200}>
        {save.isPending ? "Verifying tickers…" : "Create watchlist"}</Button>
    </div>
    <div className="watchlist-import-preview"><h3>Tickers to import</h3>
      {symbols.length ? <><ul aria-label="Tickers to import">{symbols.slice(0, 16).map((item) => <li key={item}>{item}</li>)}</ul>
        {symbols.length > 16 && <p>+{symbols.length - 16} more</p>}</>
        : <p>Paste tickers separated by spaces or commas.</p>}
      <p>{symbols.length > 200 ? "Import up to 200 tickers at a time." : "Orbit verifies the symbols through TWS before saving."}</p>
    </div>
  </form>;
}
