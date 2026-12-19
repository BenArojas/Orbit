import type { UseQueryResult } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";

export function QueryReadStatus({ name, query }: {
  name: string;
  query: Pick<UseQueryResult, "data" | "isPending" | "isFetching" | "isPaused" | "isError" | "refetch">;
}) {
  const cached = query.data !== undefined;
  if (query.isPaused) return <p role="status">Waiting for a connection to load {name}.{cached && " Showing saved data."}</p>;
  if (query.isPending) return <p role="status">Loading {name}…</p>;
  if (!query.isError) return null;
  return <p role="alert">
    {cached ? `Couldn’t refresh ${name}. Showing the last available data.` : `Couldn’t load ${name}.`}{" "}
    <Button type="button" disabled={query.isFetching} onClick={() => void query.refetch()}>
      {query.isFetching ? `Refreshing ${name}…` : `Retry ${name}`}
    </Button>
  </p>;
}
