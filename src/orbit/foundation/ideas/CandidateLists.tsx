import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { parallaxApi } from "@/modules/parallax/api";
import { errorText, ideasApi, type Candidate, type CandidatePool } from "./api";

export function CandidateLists({ pool, open }: { pool: CandidatePool; open: (name: Candidate, compare?: boolean) => void }) {
  const [list, setList] = useState(pool.watchlists[0]?.id ?? "");
  const [name, setName] = useState("");
  const [tickers, setTickers] = useState("");
  const [removeList, setRemoveList] = useState(false);
  const client = useQueryClient();
  const mutate = useMutation({ mutationFn: async (action: "import" | "delete" | number) => {
    if (action === "import") { await ideasApi.importList(name, tickers.split(/[\s,;]+/).filter(Boolean)); setName(""); setTickers(""); }
    else if (action === "delete") { await parallaxApi.deleteWatchlist(selectedList); setList(""); setRemoveList(false); }
    else await parallaxApi.watchlistRemoveInstrument(selectedList, action);
  }, onSuccess: () => client.invalidateQueries({ queryKey: ["ideas", "candidates"] }) });
  const selectedList = pool.watchlists.find((item) => item.id === list)?.id ?? pool.watchlists[0]?.id ?? "";
  const rows = pool.items.filter((item) => item.lists.includes(selectedList));
  return <section>
    <div className="ideas-row"><h2>Local watchlists</h2>
      <label>Watchlist<select aria-label="Local watchlist" value={selectedList} onChange={(e) => { setList(e.target.value); setRemoveList(false); }}>{!pool.watchlists.length && <option value="">Create a list below</option>}{pool.watchlists.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label></div>
    <div className="candidate-list">{rows.map((item) => <article className="candidate-row" key={item.conid}><div><strong>{item.symbol}</strong><p>{item.name}</p></div>
      <div className="ideas-row"><Button onClick={() => open(item)}>Chart {item.symbol}</Button><Button onClick={() => open(item, true)}>Compare {item.symbol}</Button>
        <Button disabled={mutate.isPending} onClick={() => { setList(selectedList); mutate.mutate(item.conid); }}>Remove {item.symbol}</Button></div></article>)}</div>
    {!rows.length && <p>No symbols in this list. Paste tickers below to import a list.</p>}
    {selectedList && <div className="ideas-row">{removeList ? <><span>Delete this local list and its membership?</span><Button onClick={() => { setList(selectedList); mutate.mutate("delete"); }}>Confirm delete list</Button><Button onClick={() => setRemoveList(false)}>Keep list</Button></> : <Button onClick={() => setRemoveList(true)}>Delete list</Button>}</div>}
    <form className="foundation-card import-list" onSubmit={(e) => { e.preventDefault(); mutate.mutate("import"); }}><h3>Import a local watchlist</h3>
      <p>Paste tickers separated by spaces or commas. Every ticker must resolve through TWS before a list is created. Maximum 20 lists, 200 names per import.</p>
      <label>List name<input aria-label="List name" value={name} required maxLength={100} onChange={(e) => setName(e.target.value)} /></label>
      <label>Tickers<textarea aria-label="Watchlist tickers" value={tickers} required onChange={(e) => setTickers(e.target.value)} placeholder="NVDA, MSFT, IREN" /></label>
      <Button type="submit" disabled={mutate.isPending}>Import watchlist</Button></form>
    {mutate.error && <p role="alert">{errorText(mutate.error)}</p>}
  </section>;
}
