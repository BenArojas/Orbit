import { useLayoutEffect, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { parallaxApi, type WatchlistInfo } from "@/modules/parallax/api";
import { Picker } from "../components/Picker";
import { errorText, type Candidate } from "./api";

export function StockWatchlistControl({ stock, lists, initiallyOpen }: {
  stock: Candidate; lists: WatchlistInfo[]; initiallyOpen?: boolean;
}) {
  const disclosure = useRef<HTMLDetailsElement>(null);
  useLayoutEffect(() => {
    if (initiallyOpen && disclosure.current) {
      disclosure.current.open = true;
      disclosure.current.querySelector("summary")?.focus();
    }
  }, [initiallyOpen]);
  const [list, setList] = useState("");
  const selected = lists.find(({ id }) => id === list) ?? lists[0];
  const client = useQueryClient();
  const save = useMutation({
    mutationFn: (listId: string) => parallaxApi.watchlistAddInstrument(listId, stock.conid),
    onSuccess: () => client.invalidateQueries({ queryKey: ["ideas", "candidates"] }),
  });
  if (!selected) return null;
  const added = stock.lists.includes(selected.id);
  return <details ref={disclosure} className="plan-disclosure stock-watchlist">
    <summary>Add to watchlist</summary>
    <div className="stock-watchlist-fields">
      <Picker label="Watchlist" value={selected.id} onChange={setList} disabled={save.isPending}
        groups={[{ items: lists.map(({ id, name }) => ({ value: id, label: name })) }]} />
      <Button type="button" aria-label={`Add ${stock.symbol} to watchlist`} disabled={added || save.isPending}
        onClick={() => save.mutate(selected.id)}>{added ? "In this list" : "Add to list"}</Button>
      {save.error && <small role="alert">{errorText(save.error)}</small>}
    </div>
  </details>;
}
