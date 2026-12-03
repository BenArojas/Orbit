import { test, expect, type Page } from "@playwright/test";
import { createServer, type Server } from "node:http";
import { readFile } from "node:fs/promises";
import { extname, resolve } from "node:path";
import type { AddressInfo } from "node:net";

let server: Server;
let baseURL: string;

test.beforeAll(async () => {
  const root = resolve("dist");
  const types: Record<string, string> = {
    ".js": "text/javascript",
    ".css": "text/css",
    ".html": "text/html",
    ".woff2": "font/woff2",
  };
  server = createServer(async (request, response) => {
    const url = new URL(request.url ?? "/", "http://localhost");
    const file = resolve(root, `.${decodeURIComponent(url.pathname)}`);
    if (file !== root && !file.startsWith(`${root}/`)) { response.writeHead(403).end(); return; }
    try {
      const asset = extname(file) ? file : resolve(root, "index.html");
      response.setHeader("Content-Type", types[extname(asset)] ?? "application/octet-stream");
      response.end(await readFile(asset));
    } catch { response.writeHead(404).end(); }
  });
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
  baseURL = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
});

test.afterAll(async () => {
  await new Promise<void>((done) => server.close(() => done()));
});

async function assertNoOverflow(page: Page) {
  for (const width of [1024, 1280, 1440, 1920]) {
    await page.setViewportSize({ width, height: 900 });
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow, `overflow at ${width}px`).toBeLessThanOrEqual(1);
  }
}

test("Guide opens from header, shortcut, and palette with context filtering, search, deep links, and zero overflow", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route("http://127.0.0.1:8000/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (route.request().method() === "GET" && path === "/settings") {
      return route.fulfill({ json: { theme_mode: "light" } });
    }
    return route.abort();
  });

  // Context-aware entry from Live via header Guide button
  await page.goto(`${baseURL}/live`);
  await page.getByRole("button", { name: "Open Feature Guide" }).click();
  await expect(page).toHaveURL(/\/guide\?section=live/);
  await expect(page.getByRole("heading", { name: "How Orbit works." })).toBeVisible();
  await expect(page.getByRole("tab", { name: /Live/ })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("heading", { name: /Stop rail, one-click protection/ })).toBeVisible();
  await expect(page.locator("figure.guide-visual svg").first()).toBeVisible();

  // Quick visuals collapses steps by default; Full steps expands them
  await expect(page.getByRole("button", { name: "Quick visuals" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".guide-steps-disclosure").first()).not.toHaveAttribute("open", "");
  await page.getByRole("button", { name: "Full steps" }).click();
  await expect(page.locator(".guide-steps").first()).toBeVisible();
  await page.getByRole("button", { name: "Quick visuals" }).click();

  // Switch to All, search for a specific feature, and verify empty state + reset
  await page.getByRole("tab", { name: /All/ }).click();
  const search = page.getByRole("searchbox", { name: "Search Orbit features" });
  await search.fill("keychain");
  await expect(page.getByRole("heading", { name: /Agent providers, models, and macOS Keychain/ })).toBeVisible();
  await search.fill("xyznonexistentterm");
  await expect(page.getByRole("heading", { name: /No guide topics match/ })).toBeVisible();
  await page.getByRole("button", { name: "Show all topics" }).click();
  await expect(page.getByRole("heading", { name: "Keyboard shortcuts" })).toBeVisible();

  // Deep-link from topic card back to a workspace, then reopen via '?' shortcut
  await page.getByRole("button", { name: "Open Plans" }).first().click();
  await expect(page).toHaveURL(/\/plans/);
  await page.keyboard.press("?");
  await expect(page).toHaveURL(/\/guide\?section=plans/);

  // Command Palette entry
  await page.goto(`${baseURL}/review`);
  await page.getByRole("button", { name: "Search commands" }).click();
  await page.getByRole("option", { name: "Guide" }).click();
  await expect(page).toHaveURL(/\/guide/);

  // Both themes across all four widths
  await assertNoOverflow(page);
  await page.getByRole("button", { name: "Toggle theme" }).click();
  await expect(page.locator(".plan-agent-shell")).toHaveAttribute("data-theme", "dark");
  await assertNoOverflow(page);
  expect(errors).toEqual([]);
});
