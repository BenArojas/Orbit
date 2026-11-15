import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import PaneToolbar from "./compare/PaneToolbar";
import FibCriterionRow from "./fibonacci/fib/FibCriterionRow";
import NumericFilterInput from "./screener/NumericFilterInput";

afterEach(cleanup);

it("does not commit composing Enter in chart and numeric controls", () => {
  const reference = vi.fn();
  const weight = vi.fn();
  const filter = vi.fn();
  const delegated = vi.fn();
  render(<>
    <PaneToolbar paneId="1" timeframe="1D" layout="overlay" refSymbol="SPY" refResolving={false} canRemove
      onTimeframeChange={vi.fn()} onLayoutChange={vi.fn()} onRefSubmit={reference} onRemove={vi.fn()} />
    <FibCriterionRow factor="swing_clarity" value={0.5} weight={0.5} editable onWeightChange={weight} />
    <NumericFilterInput aria-label="Filter" value="10" onChange={vi.fn()} onEnter={filter} onKeyDown={delegated} />
  </>);
  const symbol = screen.getByLabelText("Reference symbol for pane 1");
  const numericWeight = screen.getByLabelText("Weight for Swing clarity");
  const numericFilter = screen.getByLabelText("Filter");
  fireEvent.focus(symbol);
  fireEvent.change(symbol, { target: { value: "QQQ" } });
  fireEvent.change(numericWeight, { target: { value: "0.7" } });
  for (const input of [symbol, numericWeight, numericFilter]) {
    fireEvent.keyDown(input, { key: "Enter", isComposing: true });
    fireEvent.keyDown(input, { key: "Enter", keyCode: 229 });
  }
  expect(reference).not.toHaveBeenCalled();
  expect(weight).not.toHaveBeenCalled();
  expect(filter).not.toHaveBeenCalled();
  expect(delegated).toHaveBeenCalledTimes(2);
  for (const input of [symbol, numericWeight, numericFilter]) {
    fireEvent.keyDown(input, { key: "Enter", keyCode: 13 });
  }
  expect(reference).toHaveBeenCalledWith("QQQ");
  expect(weight).toHaveBeenCalledWith("swing_clarity", 0.7);
  expect(filter).toHaveBeenCalledTimes(1);
  fireEvent.blur(symbol);
  expect(reference).toHaveBeenCalledTimes(2);
  fireEvent.blur(numericWeight);
  expect(weight).toHaveBeenCalledTimes(2);
});
