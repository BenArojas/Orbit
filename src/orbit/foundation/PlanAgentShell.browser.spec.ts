import { test, expect } from "@playwright/test";
import { createServer, type Server } from "node:http";
import { readFile } from "node:fs/promises";
import { extname, resolve } from "node:path";
import type { AddressInfo } from "node:net";

let server: Server;
let baseURL: string;
test.beforeAll(async () => {
  const root = resolve("dist");
  const types: Record<string, string> = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".woff2": "font/woff2" };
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
test.afterAll(async () => { await new Promise<void>((done) => server.close(() => done())); });

test("trusted UI holds, revision invalidation, immediate exits and offline shell work in both motion modes", async ({ page }) => {
  const errors: string[] = [];
  const scripts: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("request", (request) => { if (request.resourceType() === "script") scripts.push(request.url()); });
  let settingsReads = 0;
  let agentSettings = { share_positions: false, memory_level: 1,
    connection: { provider: "openai", model: null, custom_images: false, custom_tools: false } };
  await page.route("http://127.0.0.1:8000/**", (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() === "GET" && path === "/settings") {
      settingsReads += 1;
      if (settingsReads >= 3) return route.fulfill({ json: { theme_mode: "light" } });
    }
    if (request.method() === "GET" && path === "/agent/status") {
      return route.fulfill({ json: { settings: agentSettings, credential: "missing",
        credentials: { openai: "missing", openrouter: "missing", vercel: "missing" },
        supports_images: true, supports_tools: true, memory: [], cli_available: false } });
    }
    if (request.method() === "PUT" && path === "/agent/settings") {
      agentSettings = request.postDataJSON();
      return route.fulfill({ json: agentSettings });
    }
    return route.abort();
  });
  await page.goto(baseURL);
  await expect(page.getByRole("heading", { name: "Ideas", exact: true })).toBeVisible();
  expect(scripts.some((url) => /LegacyModule-|Plans-|Live-|Review-|Settings-/.test(url))).toBe(false);
  await expect(page.locator(".plan-agent-shell")).toHaveAttribute("data-theme", "light");
  expect(settingsReads).toBe(3);
  await page.goto(`${baseURL}/foundation-test`);
  await expect(page.getByRole("heading", { name: "Test action workspace" })).toBeVisible();
  await page.getByRole("button", { name: "Open Orbit Agent" }).click();
  const start = Date.now();
  await page.clock.install({ time: start });
  await page.clock.pauseAt(start + 10_000);
  let count = 0;
  const expectCount = () => expect(page.getByLabel("Test action count")).toHaveText(String(count));
  const hold = page.getByRole("button", { name: "Arm", exact: true });

  for (const reducedMotion of ["no-preference", "reduce"] as const) {
    await page.emulateMedia({ reducedMotion });
    for (const label of ["Arm", "Place", "Widen stop", "Remove protective stop"]) {
      const button = page.getByRole("button", { name: label, exact: true });
      await button.dispatchEvent("pointerdown", { button: 0, isPrimary: true });
      await button.dispatchEvent("keydown", { key: "Enter" });
      await page.clock.runFor(500);
      await expectCount();
      await button.hover();
      await page.mouse.down();
      await page.clock.runFor(399);
      await expectCount();
      await page.mouse.up();
      await page.clock.runFor(10);
      await expectCount();
      await page.mouse.down();
      await page.clock.runFor(399);
      await expectCount();
      await page.clock.runFor(1);
      count += 1;
      await expectCount();
      await page.clock.runFor(500);
      await expectCount();
      await page.mouse.up();
    }
    for (const change of ["Revise test plan", "Change test price"]) {
      await hold.hover();
      await page.mouse.down();
      await page.clock.runFor(200);
      // A concurrent revision update, without moving focus or releasing the held pointer.
      await page.getByRole("button", { name: change }).evaluate((button: HTMLButtonElement) => button.click());
      await page.clock.runFor(400);
      await expectCount();
      await page.mouse.up();
    }
    await hold.focus();
    await page.keyboard.down("Enter");
    await page.clock.runFor(399);
    await expectCount();
    await page.keyboard.up("Enter");
    await page.clock.runFor(10);
    await expectCount();
    await page.keyboard.down("Space");
    await page.clock.runFor(400);
    count += 1;
    await expectCount();
    await page.keyboard.up("Space");
    for (const label of ["Exit", "Tighten stop", "Stop to entry", "Keep plan", "Cancel unfilled shares", "Cancel armed order", "Cancel entry order", "Flatten Orbit trades"]) {
      await page.getByRole("button", { name: label, exact: true }).click();
      count += 1;
      await expectCount();
    }
    await page.getByRole("button", { name: "Exit", exact: true }).focus();
    await page.keyboard.press("Enter");
    count += 1;
    await expectCount();
    await page.getByLabel("Test plan notes").focus();
    await page.keyboard.press("Shift+E");
    await page.keyboard.press("Shift+F");
    await expectCount();
    await page.getByLabel("Message the agent").focus();
    await page.keyboard.press("Shift+E");
    await expectCount();
    await page.getByRole("heading", { name: "Test action workspace" }).click();
    await page.keyboard.press("Shift+E");
    await page.keyboard.press("Shift+F");
    count += 2;
    await expectCount();
    await expect(page.getByText("Recorded locally. No broker request.").first()).toBeVisible();
  }
  await page.clock.resume();
  await expect(page.locator(".foundation-top")).toHaveCount(1);
  await page.keyboard.press("Control+k");
  await expect(page.getByRole("combobox", { name: "Find a command" })).toBeFocused();
  await page.keyboard.type("Review");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Review", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Open Orbit Agent" })).toHaveAttribute("aria-expanded", "false");
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  const paperConnection = page.getByRole("region", { name: "Broker connection" });
  await expect(paperConnection.getByRole("button", { name: "Connect", exact: true })).toBeVisible();
  const paperPort = paperConnection.getByText("IB Gateway · Paper API port 4002");
  await expect(paperPort).toBeHidden();
  await paperConnection.getByText("Connection details").click();
  await expect(paperPort).toBeVisible();
  await paperConnection.getByText("Connection details").click();
  await expect(page.getByRole("button", { name: "Share positions with the model" })).toHaveAttribute("aria-pressed", "false");
  await page.getByRole("button", { name: "Share positions with the model" }).click();
  await expect(page.getByRole("button", { name: "Share positions with the model" })).toHaveAttribute("aria-pressed", "true");
  await page.reload();
  await expect(page.getByRole("button", { name: "Share positions with the model" })).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "Share positions with the model" }).click();
  for (const theme of ["Concrete light", "Warm Graphite dark"]) {
    await page.getByRole("button", { name: theme }).click();
    for (const width of [1024, 1280, 1440, 1920]) {
      await page.setViewportSize({ width, height: 1000 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    }
    await page.screenshot({ path: `/private/tmp/orbit-phase3-${theme.startsWith("Concrete") ? "light" : "dark"}.png` });
  }
  await page.getByRole("button", { name: "Ideas", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Ideas", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Live", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Live", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Flatten Orbit trades", exact: true })).toBeDisabled();
  expect(errors).toEqual([]);
});
