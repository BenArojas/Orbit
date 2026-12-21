import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { AgentAnswer } from "./components/AgentAnswer";

afterEach(cleanup);

it("renders a readable heading, paragraphs and numbered steps without changing price precision", () => {
  const { container } = render(<AgentAnswer content={"### BRK.B\n**Risk** is $12.50.\n\n3. Check *volume*\n4. Review -2.10%"} />);
  expect(screen.getByText("BRK.B").tagName).toBe("STRONG");
  expect(screen.getByText("Risk").tagName).toBe("STRONG");
  expect(screen.getByText("volume").tagName).toBe("EM");
  expect(screen.getByRole("list").getAttribute("start")).toBe("3");
  expect(screen.getAllByRole("listitem").map(item => item.textContent)).toEqual(["Check volume", "Review -2.10%"]);
  expect(container.textContent).toContain("$12.50");
});

it("translates known finding names and preserves symbols, formulas and unknown identifiers", () => {
  render(<AgentAnswer coaching content={"- `planned_risk` on $SPY = 2*3*4\n- quote_unknown for XLF_2026\n- foo_planned_risk"} />);
  expect(screen.getAllByRole("listitem").map(item => item.textContent)).toEqual([
    "planned risk on $SPY = 2*3*4", "quote unavailable for XLF_2026", "foo_planned_risk",
  ]);
});

it("keeps provider markup inert", () => {
  const { container } = render(<AgentAnswer content={'[Open](javascript:evil) <img src="external">'} />);
  expect(container.querySelector("img,a,button")).toBeNull();
  expect(container.textContent).toContain('Open <img src="external">');
});
