import { expect, type Page } from "@playwright/test";

export async function checkSavedLeaders(page: Page) {
  await page.getByRole("button", { name: "Leaders", exact: true }).click();
  const leaders = page.getByRole("region", { name: "Leaders" });
  await expect(leaders.getByText(/Fred6725.*Stale/)).toBeVisible();
  await expect(leaders.getByRole("columnheader", { name: "Published RS" })).toBeVisible();
  await expect(leaders.getByRole("row").filter({ hasText: "NVDA" })).toContainText("88");
  await expect(leaders.getByText(/fixture-revision/)).toBeHidden();
  await leaders.getByText("Source details", { exact: true }).click();
  await expect(leaders.getByText(/fixture-revision/)).toHaveCount(0);
  await expect(leaders.getByRole("columnheader", { name: "Actions" })).toHaveCount(0);
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await page.getByRole("button", { name: "Show pro terminology & source metadata" }).click();
  await page.getByRole("button", { name: "Ideas", exact: true }).click();
  await page.getByRole("button", { name: "Leaders", exact: true }).click();
  await leaders.getByText("Source details", { exact: true }).click();
  await expect(leaders.getByText(/fixture-revision/)).toBeVisible();
  await leaders.getByText("Source details", { exact: true }).click();
  for (const theme of ["light", "dark"]) {
    if (await page.locator(".plan-agent-shell").getAttribute("data-theme") !== theme) {
      await page.getByRole("button", { name: "Toggle theme", exact: true }).click();
    }
    await page.setViewportSize({ width: theme === "dark" ? 1024 : 1440, height: 1000 });
    await expect(leaders.getByRole("table")).toBeVisible();
    expect(await leaders.evaluate((node) => node.scrollWidth <= node.clientWidth + 1)).toBe(true);
  }
}
