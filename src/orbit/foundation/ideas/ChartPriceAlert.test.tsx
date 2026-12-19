import { useState } from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { PrepareChartAlert } from "@/types/chartAlertPreparation";
import { ChartPriceAlert } from "./ChartPriceAlert";

const create = vi.fn();
vi.mock("./usePriceAlert", () => ({ usePriceAlert: () => ({ mutate: create, isPending: false }) }));

const stock = { conid: 101, symbol: "ALFA", name: null, lists: [], leader: false };
const proposal = { conid: 101, price: 104.5, direction: "crosses_below" } as const;
let prepare: PrepareChartAlert | undefined;

function Chart() {
  const [handler, register] = useState<PrepareChartAlert>();
  prepare = handler;
  return <ChartPriceAlert stock={stock} initialPrice={105} register={register} />;
}

afterEach(() => { cleanup(); vi.clearAllMocks(); });

it("prefills only the matching chart and saves only after the user edits and submits", async () => {
  render(<Chart />);
  const accept = prepare!;
  expect(accept({ ...proposal, conid: 102 })).toBe(false);
  expect(accept({ ...proposal, price: NaN })).toBe(false);
  act(() => { expect(accept(proposal)).toBe(true); });
  expect(accept(proposal)).toBe(false);
  const price = await screen.findByRole("spinbutton");
  expect(price).toHaveValue(104.5);
  expect(create).not.toHaveBeenCalled();
  fireEvent.change(price, { target: { value: "103" } });
  fireEvent.click(screen.getByRole("button", { name: "Create alert" }));
  expect(create).toHaveBeenCalledExactlyOnceWith({ price: "103", direction: "crosses_below" });
});

it("withdraws preparation while a user-edited alert is open or parked", async () => {
  render(<Chart />);
  const accept = prepare!;
  fireEvent.click(screen.getByRole("button", { name: "Price alert" }));
  fireEvent.change(await screen.findByRole("spinbutton"), { target: { value: "108" } });
  expect(prepare).toBeUndefined();
  fireEvent.click(screen.getByRole("button", { name: "Close alert" }));
  expect(prepare).toBeUndefined();
  expect(accept(proposal)).toBe(false);
  expect(create).not.toHaveBeenCalled();
});
