import { expect, type Page } from "@playwright/test";

async function verifySectorLoad(page: Page, evidence: string) {
  const symbols = "XLC XLY XLE XLF XLV XLI XLB XLRE XLK XLP XLU".split(" ");
  const rows = symbols.map((symbol, i) => ({
    symbol, name: symbol, conid: 1000 + i, rs_1w: i < 8 ? (8 - i) / 10 : -0.1,
    rs_1m: null, rs_3m: null, coverage: "complete",
  }));
  let release!: () => void;
  const ready = new Promise<void>((resolve) => { release = resolve; });
  await page.route("**/sectors/rotation-strip", async route => {
    await ready;
    await route.fulfill({ json: rows });
  });
  await page.setViewportSize({ width: 1440, height: 848 });
  await page.reload();
  await page.getByRole("button", { name: "Setups", exact: true }).click();
  await expect(page.locator(".sector-placeholder")).toHaveText("Loading sectors…");
  await page.evaluate(() => document.fonts.ready.then(() => true));
  const height = () => page.locator(".sector-compact-wrap").evaluate(el => el.getBoundingClientRect().height);
  const before = await height();
  release();
  await expect(page.locator(".sector-tile:visible")).toHaveCount(11);
  expect(Math.abs(await height() - before)).toBeLessThanOrEqual(1);
  await page.screenshot({ path: `${evidence}/sectors-loaded.png` });
}

export async function verifyIdeasLayout(page: Page, evidence: string) {
  await verifySectorLoad(page, evidence);
  await page.getByRole("button", { name: "Playbooks", exact: true }).click();
  await expect(page.getByLabel("Leader pullback: Minimum published RS percentile")).toHaveValue("85");
  await expect(page.getByLabel("Breakout in selective", { exact: true })).toBeChecked();
  for (const theme of ["light", "dark"]) {
    if (await page.locator(".plan-agent-shell").getAttribute("data-theme") !== theme) await page.getByRole("button", { name: "Toggle theme", exact: true }).click();
    for (const width of [1024, 1280, 1440, 1920]) {
      await page.setViewportSize({ width, height: 1100 });
      for (const [tab, heading] of [["Setups", "Setups"], ["Scanner", "Whole-Market Live Scanner"], ["Leaders", "Leaders"], ["Watchlists", "Local watchlists"], ["Alerts", "Alerts"], ["Thesis", "Start from a thesis"], ["Playbooks", "Your playbooks"]]) {
        await page.getByRole("button", { name: tab, exact: true }).click();
        await expect(page.getByRole("heading", { name: heading, exact: true })).toBeVisible();
        await expect(page.getByRole("region", { name: "Market overview" })).toHaveCount(["Setups", "Scanner"].includes(tab) ? 1 : 0);
        if (tab === "Setups") {
          await expect(page.locator(".sector-tile")).toHaveCount(11);
          await expect(page.locator(".discovery-list-top")).toHaveCount(1);
          const geometry = await page.locator(".discovery-setups-view").evaluate((root) => {
            const top = root.querySelector(".discovery-list-top")!.getBoundingClientRect().top;
            return [...root.querySelectorAll(".sector-compact-wrap, .sector-tile")].every(el => !el.getClientRects().length || el.getBoundingClientRect().bottom <= top);
          });
          expect(geometry).toBe(true);
        }
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth && [...document.querySelectorAll("main, .workspace-content, .foundation-top, .agent-dock, .foundation-card")].every((el) => el.scrollWidth <= el.clientWidth + 1))).toBe(true);
      }
    }
  }
}
