import { test, expect } from "@playwright/test";
import { createServer, type Server } from "node:http";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { extname, resolve } from "node:path";
import { spawn, type ChildProcess } from "node:child_process";
import type { AddressInfo } from "node:net";

let server: Server, backend: ChildProcess, baseURL: string, apiURL: string, directory: string;
const headers = { "X-Orbit-Session": "ideas-fixture-session-only" };

test.beforeAll(async () => {
  directory = await mkdtemp("/private/tmp/orbit-live-test-");
  backend = spawn("backend/.venv/bin/python", ["backend/tests/live_fixture.py", `${directory}/live.db`], { stdio: ["ignore", "pipe", "pipe"] });
  let errors = "";
  backend.stderr?.on("data", (chunk) => { errors += String(chunk); });
  apiURL = await new Promise<string>((done, reject) => {
    backend.once("error", reject);
    backend.once("exit", () => reject(new Error(errors)));
    backend.stdout?.once("data", (chunk) => done(`http://127.0.0.1:${JSON.parse(String(chunk)).port}`));
  });
  const root = resolve("dist");
  const types: Record<string, string> = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".woff2": "font/woff2" };
  server = createServer(async (request, response) => {
    const file = resolve(root, `.${decodeURIComponent(new URL(request.url ?? "/", "http://localhost").pathname)}`);
    if (!file.startsWith(`${root}/`)) { response.writeHead(403).end(); return; }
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
  if (server) await new Promise<void>((done) => server.close(() => done()));
  if (backend && backend.exitCode == null) {
    const stopped = new Promise<void>((done) => backend.once("exit", () => done()));
    backend.kill("SIGTERM");
    const timer = setTimeout(() => backend.kill("SIGKILL"), 5000);
    await stopped;
    clearTimeout(timer);
  }
  if (directory) await rm(directory, { recursive: true, force: true });
});

test("Live covers Scenarios 11-16 and 20: partial fill, stop edits, Target 1 fork, catch-up, holdings, and Orbit-only Flatten all", async ({ page, request }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.addInitScript((session) => {
    Object.defineProperty(window, "isTauri", { value: true });
    Object.defineProperty(window, "__TAURI_INTERNALS__", {
      value: { invoke: async (command: string) => {
        if (command === "sidecar_session") return session;
        throw new Error(`Unsupported fixture command: ${command}`);
      } },
    });
  }, headers["X-Orbit-Session"]);
  await expect.poll(async () => {
    try { return (await request.get(`${apiURL}/settings`, { headers })).status(); } catch { return 0; }
  }).toBe(200);
  await request.post(`${apiURL}/fixture/live/seed`, { headers });

  await page.route("http://127.0.0.1:8000/**", async (route) => {
    const url = new URL(route.request().url());
    const forwarded: Record<string, string> = { ...route.request().headers(), "x-orbit-session": headers["X-Orbit-Session"] };
    delete forwarded.origin;
    await route.fulfill({ response: await route.fetch({ url: `${apiURL}${url.pathname}${url.search}`, headers: forwarded }) });
  });

  async function holdButton(locator: ReturnType<typeof page.locator>, ms: number) {
    await locator.hover();
    await page.mouse.down();
    await page.waitForTimeout(ms);
    await page.mouse.up();
  }

  await page.goto(`${baseURL}/live`);
  await expect(page.getByRole("heading", { name: "Live", exact: true })).toBeVisible();
  await expect(page.getByText("IBKR connected", { exact: true })).toBeVisible();

  // Scenario 14: Partial fill card shows actual risk and one-click Cancel the rest.
  const partialCard = page.getByRole("region", { name: "Partial fill" });
  await expect(partialCard).toBeVisible();
  await expect(partialCard).toContainText("294");
  await partialCard.getByRole("button", { name: "Cancel the rest", exact: true }).click();
  await expect(partialCard).toHaveCount(0);

  // Scenario 12: Keyboard T tightens stop immediately.
  await page.getByRole("heading", { name: "Live", exact: true }).click();
  await page.keyboard.press("t");
  await expect(page.getByRole("region", { name: "Trade timeline" })).toContainText("Stop tightened");

  // Scenario 13: Inline widen requires reason, enforces max_risk limit, and requires 400 ms hold.
  await page.keyboard.press("w");
  const widen = page.getByRole("region", { name: "Widen stop inline" });
  await expect(widen).toBeVisible();
  await widen.getByLabel("New stop price", { exact: true }).fill("16.00");
  await expect(widen.getByRole("alert")).toContainText("Risk budget exceeds your per-trade limit");
  await widen.getByLabel("New stop price", { exact: true }).fill("18.15");
  await widen.getByRole("button", { name: "Support is just below", exact: true }).click();
  await holdButton(widen.getByRole("button", { name: "Hold to widen stop", exact: true }), 460);
  await expect(widen).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Trade timeline" })).toContainText("Support is just below");

  // Scenario 11: Target 1 hits -> Fork card with 3 choices -> Lock in profit moves stop to entry.
  await request.post(`${apiURL}/fixture/live/trigger-t1`, { headers });
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  const fork = page.getByRole("region", { name: "Target 1 decision" });
  await expect(fork).toBeVisible();
  await expect(fork).toContainText("Keep plan");
  await fork.getByRole("button", { name: /Lock in profit/ }).click();
  await expect(fork).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Trade timeline" })).toContainText("Stop moved to entry");

  // Scenario 16: Consistent external holdings scope alongside the working-order controls.
  const holdings = page.getByRole("region", { name: "IBKR holdings" });
  await expect(holdings.getByRole("button", { name: "Positions", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(holdings.getByRole("region", { name: "Account totals" })).toContainText("including Orbit trades");
  await expect(holdings).toContainText("PLTR $80 call");
  await expect(holdings).toContainText("At risk: $370.00");
  await expect(holdings).toContainText("Stop at $160.00");
  await holdings.getByRole("button", { name: "Exposure", exact: true }).click();
  const concentration = holdings.getByRole("table", { name: "Concentration by position" });
  await expect(concentration).toContainText("PLTR $80 call");
  await expect(concentration).toContainText("NVDA");
  await expect(concentration).not.toContainText("IREN");
  await holdings.getByRole("button", { name: "P&L drivers", exact: true }).click();
  await expect(holdings.getByRole("table", { name: "Gains" })).toContainText("NVDA");
  await expect(holdings.getByRole("table", { name: "Losses" })).toContainText("PLTR $80 call");
  await holdings.getByRole("button", { name: "Unrealized", exact: true }).click();
  await expect(holdings).toContainText("Net unrealized P&L");
  await expect(holdings).not.toContainText("IREN");
  await holdings.getByRole("button", { name: "Positions", exact: true }).click();

  const working = page.getByRole("region", { name: "Working orders" });
  await working.getByRole("button", { name: "Cancel entry #801", exact: true }).click();
  await expect(working.getByRole("button", { name: "Cancel entry #801", exact: true })).toHaveCount(0);
  const rmStop = working.getByRole("button", { name: "Remove protective stop #802", exact: true });
  await holdButton(rmStop, 150);
  await expect(rmStop).toBeVisible();
  await holdButton(rmStop, 460);
  await expect(rmStop).toHaveCount(0);

  // NVDA now shows No stop -> Protect it inline.
  await expect(holdings).toContainText("No stop");
  await holdings.getByRole("button", { name: "Protect it", exact: true }).click();
  await holdings.getByLabel("Protective stop for NVDA", { exact: true }).fill("170.00");
  await holdings.getByRole("button", { name: "Place GTC stop", exact: true }).click();
  await expect(holdings).toContainText("Stop at $170.00");

  // Scenario 15: Unmatched execution surfaces inline catch-up card (no pop-up) and Got it dismisses it cleanly.
  await request.post(`${apiURL}/fixture/live/control`, { headers, data: { unmatched: true } });
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  const catchUp = page.getByRole("region", { name: "While you were away" });
  await expect(catchUp.getByRole("region", { name: "IBKR activity" })).toContainText("unmatched execution");
  await expect(catchUp.getByRole("region", { name: "Orbit activity log" })).toBeVisible();
  await catchUp.getByRole("button", { name: /Got it/ }).click();
  await expect(catchUp).toHaveCount(0);

  // Scenario 20: Gateway drops shows truthful banner; reconnect restores.
  await request.post(`${apiURL}/fixture/live/control`, { headers, data: { connected: false } });
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect(page.getByRole("alert", { name: "Gateway disconnected" })).toContainText("Stops and targets already at IBKR keep working");
  await expect(page.getByText("IBKR disconnected", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Flatten Orbit trades", exact: true })).toBeDisabled();
  await request.post(`${apiURL}/fixture/live/control`, { headers, data: { connected: true } });
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect(page.getByRole("button", { name: "Flatten Orbit trades", exact: true })).toBeEnabled();
  await expect(page.getByRole("alert", { name: "Gateway disconnected" })).toHaveCount(0);

  // D45: Flatten Orbit trades exits IREN while leaving NVDA and PLTR untouched!
  await page.getByRole("button", { name: "Flatten Orbit trades", exact: true }).click();
  await expect.poll(async () => {
    const afterFlat = await (await request.post(`${apiURL}/fixture/live/control`, { headers, data: {} })).json();
    return afterFlat.positions;
  }).toEqual([10, 20]);

  // Both themes across all 4 required widths pass overflow checks.
  for (const theme of ["light", "dark"]) {
    if (await page.locator(".plan-agent-shell").getAttribute("data-theme") !== theme) {
      await page.getByRole("button", { name: "Toggle theme", exact: true }).click();
    }
    for (const width of [1024, 1280, 1440, 1920]) {
      await page.setViewportSize({ width, height: 1100 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth &&
        [...document.querySelectorAll("main, .workspace-content, .foundation-card")].every((el) => el.scrollWidth <= el.clientWidth + 1))).toBe(true);
    }
  }
  expect(errors).toEqual([]);
});
