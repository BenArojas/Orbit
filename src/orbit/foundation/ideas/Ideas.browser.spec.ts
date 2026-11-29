import { test, expect, type APIRequestContext, type Locator, type Page } from "@playwright/test";
import { createServer, type Server } from "node:http";
import { mkdtemp, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { extname, resolve } from "node:path";
import { spawn, type ChildProcess } from "node:child_process";
import type { AddressInfo } from "node:net";

let server: Server;
let backend: ChildProcess;
let baseURL: string;
let apiURL: string;
let directory: string;
const secret = "ideas-fixture-session-only";
const evidence = "/private/tmp/orbit-phase4-evidence";
const gateway = process.env.ORBIT_IDEAS_GATEWAY === "1";

test.beforeAll(async () => {
  directory = await mkdtemp("/private/tmp/orbit-ideas-test-");
  await mkdir(evidence, { recursive: true });
  backend = spawn("backend/.venv/bin/python", ["backend/tests/ideas_fixture.py", `${directory}/ideas.db`, ...(gateway ? ["--gateway"] : [])], { stdio: ["ignore", "pipe", "pipe"] });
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
    const timeout = setTimeout(() => backend.kill("SIGKILL"), 5_000);
    await stopped; clearTimeout(timeout);
  }
  if (directory) await rm(directory, { recursive: true, force: true });
});
test.beforeEach(async ({ page }) => {
  await page.addInitScript((token) => {
    Object.defineProperty(window, "isTauri", { value: true });
    Object.defineProperty(window, "__TAURI_INTERNALS__", {
      value: {
        invoke: async (command: string) => {
          if (command === "sidecar_session") return token;
          throw new Error(`Unsupported fixture command: ${command}`);
        },
      },
    });
  }, secret);
});
test.afterEach(async ({ page }) => { await page.unrouteAll({ behavior: "ignoreErrors" }); });

if (!gateway) test("Ideas journeys use Python evaluation, durable local edits, charts and honest coverage in both themes and four widths", async ({ page, request }) => {
  const errors: string[] = [];
  const scripts: string[] = [];
  const mutations: string[] = [];
  let rejectDrawing = false;
  let rejectedDrawingWrites = 0;
  page.on("pageerror", (error) => errors.push(error.stack ?? error.message));
  page.on("request", (req) => {
    if (req.resourceType() === "script") scripts.push(req.url());
    if (["POST", "PUT", "PATCH", "DELETE"].includes(req.method())) mutations.push(new URL(req.url()).pathname);
  });
  await expect.poll(async () => {
    try { return (await request.get(`${apiURL}/settings`, { headers: { "X-Orbit-Session": secret } })).status(); } catch { return 0; }
  }).toBe(200);
  await page.route("http://127.0.0.1:8000/**", async (route) => {
    const url = new URL(route.request().url());
    if (rejectDrawing && url.pathname === "/drawings" && route.request().method() === "POST") { rejectedDrawingWrites++; return route.fulfill({ status: 503, json: { detail: "Fixture drawing failure" } }); }
    const headers: Record<string, string> = { ...route.request().headers(), "x-orbit-session": secret };
    delete headers.origin;
    const response = await route.fetch({ url: `${apiURL}${url.pathname}${url.search}`, headers });
    await route.fulfill({ response });
  });
  await page.goto(`${baseURL}/ideas`);
  await expect(page.locator(".market-stance")).toHaveText("selective");
  await expect(page.getByText(/10 of 11 available/)).toBeVisible();
  await expect(page.getByRole("article", { name: "NVDA", exact: true })).toHaveCount(1);
  expect(scripts.some((url) => /IdeasChart-|lightweight-charts/.test(url))).toBe(false);
  const nvdaSetup = page.getByRole("article", { name: "NVDA", exact: true });
  const disclosure = nvdaSetup.getByRole("button", { name: /Evidence|more/ });
  await disclosure.focus();
  await page.keyboard.press("Enter");
  await expect(nvdaSetup.getByRole("button", { name: "Show less" })).toHaveAttribute("aria-expanded", "true");
  await expect(nvdaSetup.locator(".setup-reference dd")).toHaveText(/^\$/);
  await expect(nvdaSetup.getByText("Rule checks", { exact: true })).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(disclosure).toHaveAttribute("aria-expanded", "false");
  await expect(nvdaSetup.locator(".setup-evidence")).toBeHidden();

  await page.getByText(/^Scan details/).click();
  await expect(page.getByText(/^Off in selective · Breakout$/)).toBeVisible();

  await page.getByRole("button", { name: "Playbooks", exact: true }).click();
  await page.getByLabel("Leader pullback: Minimum published RS percentile").fill("85");
  await page.getByLabel("Breakout in selective", { exact: true }).check();
  await page.getByRole("button", { name: "Save playbooks", exact: true }).click();
  await expect(page.getByText("Playbooks saved. Setups re-evaluated with the new rules.")).toBeVisible();
  await page.getByRole("button", { name: "Setups", exact: true }).click();
  await expect(page.getByRole("article", { name: "NVDA", exact: true })).toHaveCount(1);
  await page.getByRole("button", { name: "Compare NVDA", exact: true }).first().click();
  await expect(page.getByLabel("Strength timeframe")).toHaveValue("1min");
  await page.getByRole("button", { name: "Returns", exact: true }).click();
  await expect(page.getByText("Leading SPY", { exact: true })).toBeVisible();
  await page.getByLabel("Compare peers", { exact: true }).fill("AMD");
  await page.getByRole("button", { name: "Compare peers", exact: true }).click();
  await expect(page.getByRole("option", { name: "AMD", exact: true })).toHaveCount(1);
  await page.getByLabel("RS benchmark", { exact: true }).selectOption("sector");
  await expect(page.getByText("Leading SMH", { exact: true })).toBeVisible();

  for (const theme of ["light", "dark"]) {
    if (await page.locator(".plan-agent-shell").getAttribute("data-theme") !== theme) await page.getByRole("button", { name: "Toggle theme", exact: true }).click();
    for (const width of [1024, 1280, 1440, 1920]) {
      await page.setViewportSize({ width, height: 1100 });
      await expect(page.getByRole("img", { name: /Returns from a common start/ })).toBeVisible();
      await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth && [...document.querySelectorAll("main, .workspace-content, .foundation-top, .agent-dock")].every((el) => el.scrollWidth <= el.clientWidth + 1))).toBe(true);
      await page.screenshot({ path: `${evidence}/${theme}-${width}-compare.png` });
    }
  }
  await page.getByRole("combobox", { name: /^(Search ticker|Change symbol)$/ }).fill("MSFT");
  await page.getByRole("combobox", { name: /^(Search ticker|Change symbol)$/ }).press("Enter");
  await page.getByRole("button", { name: "Compare", exact: true }).click();
  await page.getByRole("button", { name: "Returns", exact: true }).click();
  await expect(page.getByText("Lagging SPY", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Chart", exact: true }).click();
  await expect(page.locator(".ideas-chart-host canvas").first()).toBeVisible();
  const range = page.getByLabel("Visible chart range", { exact: true });
  await expect(range).not.toHaveText("Visible bars: ");
  const before = await range.innerText();
  const host = page.locator(".ideas-chart-host");
  await host.hover(); await page.mouse.wheel(0, -500);
  await expect(range).not.toHaveText(before);
  const zoomed = await range.innerText();
  const box = (await host.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + 140); await page.mouse.down(); await page.mouse.move(box.x + box.width / 2 + 100, box.y + 140, { steps: 8 }); await page.mouse.up();
  await expect(range).not.toHaveText(zoomed);
  const resize = page.locator(".ideas-chart-resize");
  const size = (await resize.boundingBox())!;
  await page.mouse.move(size.x + size.width - 3, size.y + size.height - 3); await page.mouse.down(); await page.mouse.move(size.x + size.width - 3, size.y + size.height + 100, { steps: 8 }); await page.mouse.up();
  await expect.poll(async () => (await resize.boundingBox())!.height).toBeGreaterThan(size.height + 50);
  await page.getByRole("button", { name: "Horizontal level", exact: true }).click();
  await host.click({ position: { x: 200, y: 150 } });
  await expect(page.getByText(/Drawings: 1/)).toBeVisible();
  rejectDrawing = true;
  // Separate drawing clicks beyond the chart library's 500 ms double-click window.
  await page.waitForTimeout(600);
  await page.getByRole("button", { name: "Fit chart", exact: true }).click();
  await page.getByRole("button", { name: "Horizontal level", exact: true }).click();
  await expect(page.getByRole("button", { name: "Horizontal level", exact: true })).toHaveAttribute("aria-pressed", "true");
  await host.hover({ position: { x: 300, y: 200 } });
  await host.click({ position: { x: 300, y: 200 } });
  await expect.poll(() => rejectedDrawingWrites).toBe(1);
  await expect(page.getByRole("alert").filter({ hasText: "Drawing was not saved. Reconnect and try again." })).toBeVisible();
  await expect(page.getByText(/Drawings: 1/)).toBeVisible();
  rejectDrawing = false;
  await page.getByRole("button", { name: "Pointer", exact: true }).click();
  await verifyChartTools(page, request, host);
  const alertBell = page.getByRole("button", { name: "Price alert", exact: true });
  const alertPopup = page.getByRole("dialog", { name: /^Alert for / });
  const plotTop = () => host.evaluate((node) => node.getBoundingClientRect().top + window.scrollY);
  const beforeAlert = await plotTop();
  await alertBell.press("Enter");
  await expect(alertPopup.getByLabel("Price ($)", { exact: true })).toBeFocused();
  await expect.poll(plotTop).toBeCloseTo(beforeAlert, 0);
  await page.keyboard.press("Escape");
  await expect(alertPopup).toBeHidden();
  await expect(alertBell).toBeFocused();
  await alertBell.click();
  await alertPopup.getByLabel("Price ($)", { exact: true }).fill("105");
  await alertPopup.getByRole("button", { name: "Create alert", exact: true }).click();
  await expect(alertPopup).toBeHidden();

  for (const theme of ["light", "dark"]) {
    if (await page.locator(".plan-agent-shell").getAttribute("data-theme") !== theme) await page.getByRole("button", { name: "Toggle theme", exact: true }).click();
    for (const width of [1024, 1280, 1440, 1920]) {
      await page.setViewportSize({ width, height: 1100 });
      await expect.poll(async () => {
        const { hostWidth, canvasWidth } = await host.evaluate((el) => ({ hostWidth: el.clientWidth, canvasWidth: el.querySelector("canvas")!.getBoundingClientRect().width }));
        return canvasWidth <= hostWidth && canvasWidth > hostWidth - 100;
      }).toBe(true);
      await expect.poll(() => page.evaluate(() => [...document.querySelectorAll("main, .workspace-content")].every((el) => el.scrollWidth <= el.clientWidth + 1))).toBe(true);
      await host.scrollIntoViewIfNeeded();
      await page.screenshot({ path: `${evidence}/${theme}-${width}-chart.png` });
    }
  }
  await page.getByLabel("Chart timeframe", { exact: true }).selectOption("5min");
  await expect(page.getByText(/History unavailable for this timeframe/)).toBeVisible();
  await expect(page.getByText("9 EMA needs 27 5-minute bars; 0 available.", { exact: true })).toBeVisible();
  await page.getByRole("combobox", { name: /^(Search ticker|Change symbol)$/ }).fill("NEW");
  await page.getByRole("combobox", { name: /^(Search ticker|Change symbol)$/ }).press("Enter");
  await expect(page.getByText(/200 SMA needs 200 days; 100 available/)).toBeVisible();
  await page.getByLabel("Chart timeframe", { exact: true }).selectOption("1w");
  await expect(page.getByText(/200 SMA needs 200 weeks/)).toBeVisible();
  await expect(page.getByText(/9 EMA needs 27 weeks; 20 available/)).toBeVisible();
  await page.getByRole("button", { name: "Compare", exact: true }).click();
  await expect(page.getByText("No verified sector benchmark.")).toBeVisible();
  await page.getByRole("button", { name: "Returns", exact: true }).click();
  await expect(page.getByText(/Unavailable — no verified mapping/)).toBeVisible();
  await page.getByLabel("Compare period", { exact: true }).selectOption("1Y");
  await expect(page.getByText("Comparison unavailable", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Back to ideas", exact: true }).click();
  await page.getByRole("button", { name: "Alerts", exact: true }).click();
  await expect(page.getByText("MSFT crosses above 105", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Watchlists", exact: true }).click();
  const showImport = page.getByRole("button", { name: "Import watchlist", exact: true });
  if (await showImport.isVisible()) await showImport.click();
  await page.getByLabel("List name", { exact: true }).fill("Semis");
  await page.getByLabel("Watchlist tickers", { exact: true }).fill("AMD");
  await page.getByRole("button", { name: "Create watchlist", exact: true }).click();
  await expect(page.getByLabel("Local watchlist", { exact: true })).toHaveValue(/.+/);
  await expect(page.getByRole("option", { name: "Semis", exact: true })).toHaveCount(1);
  await expect(page.getByRole("button", { name: "Chart AMD", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Thesis", exact: true }).click();
  await page.getByLabel("Idea notes", { exact: true }).fill("NVDA: wait for a confirmed pullback.");
  await page.getByRole("button", { name: "Review", exact: true }).click();
  await page.getByRole("button", { name: "Ideas", exact: true }).click();
  await page.getByRole("button", { name: "Thesis", exact: true }).click();
  await expect(page.getByLabel("Idea notes", { exact: true })).toHaveValue("NVDA: wait for a confirmed pullback.");
  await page.reload();
  await page.getByRole("button", { name: "Playbooks", exact: true }).click();
  await expect(page.getByLabel("Leader pullback: Minimum published RS percentile")).toHaveValue("85");
  await expect(page.getByLabel("Breakout in selective", { exact: true })).toBeChecked();
  for (const theme of ["light", "dark"]) {
    if (await page.locator(".plan-agent-shell").getAttribute("data-theme") !== theme) await page.getByRole("button", { name: "Toggle theme", exact: true }).click();
    for (const width of [1024, 1280, 1440, 1920]) {
      await page.setViewportSize({ width, height: 1100 });
      for (const [tab, heading] of [["Setups", "Matching tickers"], ["Leaders", "Leaders"], ["Watchlists", "Local watchlists"], ["Alerts", "Alerts"], ["Thesis", "Start from a thesis"], ["Playbooks", "Your playbooks"]]) {
        await page.getByRole("button", { name: tab, exact: true }).click();
        await expect(page.getByRole("heading", { name: heading, exact: true })).toBeVisible();
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth && [...document.querySelectorAll("main, .workspace-content, .foundation-top, .agent-dock, .foundation-card")].every((el) => el.scrollWidth <= el.clientWidth + 1))).toBe(true);
      }
    }
  }
  expect(mutations.some((path) => /orders|engine\/plans|arm|place|cancel/.test(path))).toBe(false);
  expect(errors).toEqual([]);
});

async function verifyChartTools(page: Page, request: APIRequestContext, host: Locator) {
  const toolbar = page.getByRole("toolbar", { name: "Chart tools" });
  const pointer = toolbar.getByRole("button", { name: "Pointer", exact: true });
  const horizontal = toolbar.getByRole("button", { name: "Horizontal level", exact: true });
  const trend = toolbar.getByRole("button", { name: "Trend line", exact: true });
  await expect(toolbar.getByRole("button", { name: /Ray|Rectangle/ })).toHaveCount(0);
  await pointer.focus();
  await page.keyboard.press("ArrowRight");
  await expect(horizontal).toBeFocused();
  await page.keyboard.press("ArrowRight");
  await expect(trend).toBeFocused();

  await trend.click();
  await host.click({ position: { x: 280, y: 150 } });
  await host.click({ position: { x: 490, y: 260 } });
  await expect(page.getByText(/Drawings: 2/)).toBeVisible();

  const readTrend = async () => {
    const result = await request.get(`${apiURL}/drawings/2`, { headers: { "X-Orbit-Session": secret } });
    const drawings = await result.json() as { kind: string; anchors: { time: number; price: number }[] }[];
    return drawings.find((drawing) => drawing.kind === "trend_line")!.anchors;
  };
  const before = await readTrend();
  await host.click({ position: { x: 380, y: 202 } });
  await expect(page.getByRole("button", { name: "Delete drawing", exact: true })).toBeVisible();
  const bounds = (await host.boundingBox())!;
  await page.mouse.move(bounds.x + 280, bounds.y + 150);
  await page.mouse.down();
  await page.mouse.move(bounds.x + 330, bounds.y + 184, { steps: 7 });
  await page.mouse.up();
  await expect.poll(async () => (await readTrend())[0]).not.toEqual(before[0]);
  expect((await readTrend())[1]).toEqual(before[1]);
  await expect(page.getByText(/Drawing was not deleted/)).toHaveCount(0);
  const ema = page.getByRole("button", { name: "9 EMA", exact: true });
  const canvas = await host.locator("canvas").first().elementHandle();
  await ema.click();
  await expect(ema).toHaveAttribute("aria-pressed", "false");
  expect(await canvas?.evaluate((node) => node.isConnected)).toBe(true);
  await ema.click();
}

if (gateway) test("Ideas read-only Gateway journeys with isolated local edits and no broker orders", async ({ page, request }) => {
  test.setTimeout(300_000);
  const errors: string[] = [];
  const captured: Record<string, unknown> = {};
  const mutations: string[] = [];
  page.on("pageerror", (error) => errors.push(error.stack ?? error.message));
  await expect.poll(async () => {
    try { return (await request.get(`${apiURL}/settings`, { headers: { "X-Orbit-Session": secret } })).status(); } catch { return 0; }
  }, { timeout: 45_000 }).toBe(200);
  await page.route("http://127.0.0.1:8000/**", async (route) => {
    const url = new URL(route.request().url());
    const headers: Record<string, string> = { ...route.request().headers(), "x-orbit-session": secret };
    delete headers.origin;
    const response = await route.fetch({ url: `${apiURL}${url.pathname}${url.search}`, headers, timeout: 120_000 });
    if (route.request().method() === "GET") captured[`${url.pathname}${url.search}`] = response.headers()["content-type"]?.includes("application/json") ? await response.json() : { status: response.status(), error: await response.text() };
    else mutations.push(url.pathname);
    await route.fulfill({ response });
  });
  await page.goto(`${baseURL}/ideas`);
  await expect(page.locator(".market-stance")).toHaveText(/^(healthy|selective|defensive)$/, { timeout: 120_000 });
  await page.getByText(/^Scan details/).click();
  await page.screenshot({ path: `${evidence}/gateway-morning.png` });
  await page.getByRole("button", { name: "Watchlists", exact: true }).click();
  const showImport = page.getByRole("button", { name: "Import watchlist", exact: true });
  if (await showImport.isVisible()) await showImport.click();
  await page.getByLabel("List name", { exact: true }).fill("Gateway evidence");
  await page.getByLabel("Watchlist tickers", { exact: true }).fill("NVDA");
  await page.getByRole("button", { name: "Create watchlist", exact: true }).click();
  await expect(page.getByRole("button", { name: "Chart NVDA", exact: true })).toBeVisible({ timeout: 120_000 });
  await page.getByRole("button", { name: "Chart NVDA", exact: true }).click();
  await expect(page.locator(".ideas-chart-host canvas").first()).toBeVisible({ timeout: 120_000 });
  await page.getByRole("button", { name: "Horizontal level", exact: true }).click();
  await page.locator(".ideas-chart-host").click({ position: { x: 200, y: 150 } });
  await expect(page.getByText(/Drawings: 1/)).toBeVisible();
  const range = page.getByLabel("Visible chart range", { exact: true });
  const before = await range.innerText();
  await page.locator(".ideas-chart-host").hover(); await page.mouse.wheel(0, -400);
  await expect(range).not.toHaveText(before);
  for (const mode of ["Chart", "Compare"]) {
    await page.getByRole("button", { name: mode, exact: true }).click();
    if (mode === "Compare") await expect(page.getByText(/^(Leading|Lagging|In line with) SPY$/)).toBeVisible({ timeout: 120_000 });
    for (const theme of ["light", "dark"]) {
      if (await page.locator(".plan-agent-shell").getAttribute("data-theme") !== theme) await page.getByRole("button", { name: "Toggle theme", exact: true }).click();
      for (const width of [1024, 1280, 1440, 1920]) {
        await page.setViewportSize({ width, height: 1100 });
        await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth && [...document.querySelectorAll("main, .workspace-content, .foundation-top, .agent-dock")].every((el) => el.scrollWidth <= el.clientWidth + 1))).toBe(true);
        await page.screenshot({ path: `${evidence}/gateway-${theme}-${width}-${mode.toLowerCase()}.png` });
      }
    }
  }
  await page.getByRole("button", { name: "Back to ideas", exact: true }).click();
  await page.getByRole("button", { name: "Playbooks", exact: true }).click();
  await page.getByLabel("Leader pullback: Minimum published RS percentile").fill("85");
  await page.getByRole("button", { name: "Save playbooks", exact: true }).click();
  await expect(page.getByText("Playbooks saved. Setups re-evaluated with the new rules.")).toBeVisible({ timeout: 120_000 });
  const pool = await (await request.get(`${apiURL}/engine/candidates`, { headers: { "X-Orbit-Session": secret } })).json();
  const nvda = pool.items.find((item: { symbol: string }) => item.symbol === "NVDA");
  const evaluation = await (await request.get(`${apiURL}/engine/analysis/${nvda.conid}`, { headers: { "X-Orbit-Session": secret } })).json();
  expect(evaluation.playbooks.find((p: { id: string }) => p.id === "lpb").rules.find((r: { rule: string }) => r.rule === "published_rs").required).toBe(85);
  captured["tuned_nvda_evaluation"] = evaluation;
  await page.getByRole("button", { name: "Setups", exact: true }).click();
  await page.screenshot({ path: `${evidence}/gateway-tuned-setups.png` });
  await writeFile(`${evidence}/gateway-responses.json`, JSON.stringify(captured, null, 2));
  expect(mutations.some((path) => /orders|engine\/plans|arm|place|cancel/.test(path))).toBe(false);
  expect(errors).toEqual([]);
});

if (!gateway) test("chart draft keeps the chart mounted and reopens saved work", async ({ page }) => {
  let historyUnavailable = false;
  await page.route("http://127.0.0.1:8000/**", async (route) => {
    const url = new URL(route.request().url());
    if (historyUnavailable && url.pathname === "/engine/chart/1") {
      return route.fulfill({ status: 503, json: { detail: { message: "Fixture history unavailable" } } });
    }
    const headers: Record<string, string> = { ...route.request().headers(), "x-orbit-session": secret };
    delete headers.origin;
    const response = await route.fetch({ url: `${apiURL}${url.pathname}${url.search}`, headers });
    await route.fulfill({ response });
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(`${baseURL}/ideas`);
  await page.getByRole("combobox", { name: /^(Search ticker|Change symbol)$/ }).fill("NVDA");
  await page.getByRole("combobox", { name: /^(Search ticker|Change symbol)$/ }).press("Enter");
  const editor = await openDraftWithoutResettingChart(page);
  await fillChartDraft(editor);
  await captureChartDraftPreview(page, editor, (unavailable) => { historyUnavailable = unavailable; });
  await editor.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(editor.getByText(/Draft saved/)).toBeVisible();
  await page.goto(`${baseURL}/plans`);
  await page.getByRole("button", { name: "Reopen NVDA draft", exact: true }).click();
  await expect(editor.getByLabel("Protective stop ($)", { exact: true })).toHaveValue("96");
  await expect(page.locator(".ideas-chart-host canvas").first()).toBeVisible();
});

async function openDraftWithoutResettingChart(page: Page) {
  await page.getByLabel("Chart timeframe", { exact: true }).selectOption("1w");
  const host = page.locator(".ideas-chart-host");
  const range = page.getByLabel("Visible chart range", { exact: true });
  await expect(host.locator("canvas").first()).toBeVisible();
  const fitted = await range.innerText();
  await host.hover();
  await page.mouse.wheel(0, -380);
  await expect(range).not.toHaveText(fitted);
  const zoomed = await range.innerText();
  const originalCanvas = await host.locator("canvas").first().elementHandle();

  await page.getByRole("button", { name: "Draft a plan", exact: true }).click();
  const editor = page.getByRole("form", { name: "Draft a stock plan" });
  await expect(editor).toBeVisible();
  await expect.poll(async () => {
    const plot = await page.locator(".ideas-chart-resize").boundingBox();
    const form = await editor.boundingBox();
    return Math.abs((plot?.y ?? 0) - (form?.y ?? -100));
  }).toBeLessThan(2);
  expect(await originalCanvas?.evaluate((canvas) => canvas.isConnected)).toBe(true);
  await expect(page.getByLabel("Chart timeframe", { exact: true })).toHaveValue("1w");
  await expect(range).toHaveText(zoomed);
  return editor;
}

async function fillChartDraft(editor: Locator) {
  await editor.getByLabel("Entry limit ($)", { exact: true }).fill("100");
  await editor.getByLabel("Entry limit ($)", { exact: true }).press("Tab");
  await expect(editor.getByLabel("Protective stop ($)", { exact: true })).toBeFocused();
  await expect(editor.getByLabel("Entry limit ($)", { exact: true }).locator("..")).toHaveAttribute("data-complete", "true");
  await editor.getByLabel("Protective stop ($)", { exact: true }).fill("95");
  await expect(editor.getByText("100 shares", { exact: true })).toBeVisible();
  await editor.getByLabel("Protective stop ($)", { exact: true }).fill("96");
  await expect(editor.getByText("125 shares", { exact: true })).toBeVisible();
  const add = editor.getByRole("button", { name: "Add second target", exact: true });
  await add.click();
  const second = editor.getByLabel("Target 2 ($)", { exact: true });
  await expect(second).toBeFocused();
  await second.fill("110");
  await editor.getByRole("button", { name: "Remove second target", exact: true }).click();
  await expect(second).toHaveCount(0);
  await expect(add).toBeFocused();
}

async function captureChartDraftPreview(page: Page, editor: Locator, setUnavailable: (unavailable: boolean) => void) {
  await page.getByLabel("Chart timeframe", { exact: true }).selectOption("1d");
  await expect(page.getByText(/Drawings: 0 · 1d · completed bars/)).toBeVisible();
  await expect(editor.getByLabel("Protective stop ($)", { exact: true })).toHaveValue("96");
  setUnavailable(true);
  await page.getByLabel("Chart timeframe", { exact: true }).selectOption("4h");
  await expect(page.getByText("History unavailable for this timeframe · showing daily candles.")).toBeVisible();
  await expect(page.locator(".ideas-chart-host canvas").first()).toBeVisible();
  setUnavailable(false);
  await page.getByRole("button", { name: "Retry chart updates", exact: true }).click();
  await expect(page.getByText(/Drawings: 0 · 4h/)).toBeVisible();
  await page.getByLabel("Chart timeframe", { exact: true }).selectOption("1d");
  await page.locator(".chart-plan-workspace").scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${evidence}/chart-plan-desktop.png` });
  await page.setViewportSize({ width: 820, height: 1000 });
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await editor.scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${evidence}/chart-plan-narrow.png` });
}


function hasPaintedLevel(host: Locator) {
  return host.evaluate((node) => Array.from(node.querySelectorAll("canvas")).some((canvas) => {
    if (canvas.width < 300 || canvas.height < 200) return false;
    const image = canvas.getContext("2d")?.getImageData(100, 0, 1, canvas.height).data;
    if (!image) return false;
    for (let index = 0; index < image.length; index += 4) {
      if (image[index] === 41 && image[index + 1] === 98 && image[index + 2] === 255 && image[index + 3] === 255) return true;
    }
    return false;
  }));
}

if (!gateway) test("chart keeps candles and drawings through a delayed timeframe response", async ({ page }) => {
  let releaseDrawing!: () => void;
  let releaseHistory!: () => void;
  const drawingDelay = new Promise<void>((resolve) => { releaseDrawing = resolve; });
  const historyDelay = new Promise<void>((resolve) => { releaseHistory = resolve; });
  await page.route("http://127.0.0.1:8000/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/drawings" && route.request().method() === "POST") await drawingDelay;
    if (url.pathname === "/engine/chart/3" && url.searchParams.get("timeframe") === "1w") await historyDelay;
    const headers = { ...route.request().headers(), "x-orbit-session": secret } as Record<string, string>;
    delete headers.origin;
    await route.fulfill({ response: await route.fetch({ url: `${apiURL}${url.pathname}${url.search}`, headers }) });
  });
  try {
    await page.goto(`${baseURL}/ideas`);
    await page.getByRole("combobox", { name: /^(Search ticker|Change symbol)$/ }).fill("NEW");
    await page.getByRole("combobox", { name: /^(Search ticker|Change symbol)$/ }).press("Enter");
    const host = page.locator(".ideas-chart-host");
    const canvas = await host.locator("canvas").first().elementHandle();
    await page.getByRole("button", { name: "Horizontal level", exact: true }).click();
    await host.click({ position: { x: 260, y: 175 } });
    await expect.poll(() => hasPaintedLevel(host)).toBe(true);
    await expect(page.getByText(/Drawings: 0 · 1d/)).toBeVisible();
    releaseDrawing();
    await expect(page.getByText(/Drawings: 1 · 1d/)).toBeVisible();

    const timeframe = page.getByLabel("Chart timeframe", { exact: true });
    await expect(timeframe.locator("option")).toHaveText([
      "1 minute", "5 minutes", "15 minutes", "30 minutes", "1 hour", "4 hours", "Daily", "Weekly", "Monthly",
    ]);
    await timeframe.selectOption("1w");
    await expect(page.getByText("Loading weekly candles · showing daily candles.")).toBeVisible();
    expect(await canvas?.evaluate((node) => node.isConnected)).toBe(true);
    expect(await hasPaintedLevel(host)).toBe(true);
    releaseHistory();
    await expect(page.getByText(/Drawings: 1 · 1w/)).toBeVisible();
    expect(await canvas?.evaluate((node) => node.isConnected)).toBe(true);
    await expect.poll(() => hasPaintedLevel(host)).toBe(true);
    await timeframe.selectOption("4h");
    await expect(page.getByText(/Drawings: 1 · 4h/)).toBeVisible();
    await timeframe.selectOption("1m");
    await expect(page.getByText(/Drawings: 1 · 1m/)).toBeVisible();
    expect(await canvas?.evaluate((node) => node.isConnected)).toBe(true);
  } finally {
    releaseDrawing();
    releaseHistory();
  }
});

type ControlledChartStream = {
  streams: { conid: number; interval: string; aborted: boolean }[];
  push: (index: number, candle: Record<string, unknown>, complete?: boolean) => void;
  disconnect: (index: number) => void;
};

declare global {
  interface Window { controlledChart: ControlledChartStream }
}

async function installChartStreamFixture(page: Page) {
  await page.addInitScript(() => {
    const original = window.fetch.bind(window);
    const encoder = new TextEncoder();
    const streams: ControlledChartStream["streams"] = [];
    const controllers: ReadableStreamDefaultController<Uint8Array>[] = [];
    const control: ControlledChartStream = {
      streams,
      push: (index, candle, complete = false) => {
        const stream = streams[index];
        controllers[index].enqueue(encoder.encode(JSON.stringify({
          type: "bar", conid: stream.conid, timeframe: stream.interval, candle, complete,
        }) + "\n"));
      },
      disconnect: (index) => controllers[index].error(new Error("Fixture transport disconnected")),
    };
    (window as Window & { controlledChart: ControlledChartStream }).controlledChart = control;
    window.fetch = async (input, options) => {
      const url = new URL(typeof input === "string" ? input : input instanceof URL ? input.href : input.url, location.href);
      const match = /^\/engine\/chart\/(\d+)\/stream$/.exec(url.pathname);
      if (!match) return original(input, options);
      const stream = { conid: Number(match[1]), interval: url.searchParams.get("timeframe")!, aborted: false };
      streams.push(stream);
      const body = new ReadableStream<Uint8Array>({
        start: (controller) => {
          controllers.push(controller);
          options?.signal?.addEventListener("abort", () => {
            stream.aborted = true;
            try { controller.error(new DOMException("Aborted", "AbortError")); } catch {}
          }, { once: true });
        },
      });
      return new Response(body, { headers: { "Content-Type": "application/x-ndjson" } });
    };
  });
}

if (!gateway) test("chart candle rollover, recovery, and changing subscriptions keep the plot mounted", async ({ page }) => {
  await installChartStreamFixture(page);
  let snapshots = 0;
  await page.route("http://127.0.0.1:8000/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/engine/chart/1") snapshots++;
    const headers: Record<string, string> = { ...route.request().headers(), "x-orbit-session": secret };
    delete headers.origin;
    await route.fulfill({ response: await route.fetch({ url: `${apiURL}${url.pathname}${url.search}`, headers }) });
  });
  await page.goto(`${baseURL}/ideas`);
  const open = async (ticker: string) => {
    await page.getByRole("combobox", { name: /^(Search ticker|Change symbol)$/ }).fill(ticker);
    await page.getByRole("combobox", { name: /^(Search ticker|Change symbol)$/ }).press("Enter");
  };
  await open("NVDA");
  const chart = page.locator(".ideas-chart-host canvas").first();
  const canvas = await chart.elementHandle();
  await expect.poll(() => page.evaluate(() => window.controlledChart.streams[0]?.conid)).toBe(1);
  await page.getByRole("button", { name: "Draft a plan", exact: true }).click();
  const editor = page.getByRole("form", { name: "Draft a stock plan" });
  await editor.getByLabel("Entry limit ($)", { exact: true }).fill("101");
  await exerciseChartFeed(page, () => snapshots);
  await expect(editor.getByLabel("Entry limit ($)", { exact: true })).toHaveValue("101");
  expect(await canvas?.evaluate((node) => node.isConnected)).toBe(true);
  await page.getByLabel("Chart timeframe", { exact: true }).selectOption("15min");
  await expect.poll(() => page.evaluate(() => window.controlledChart.streams.map(({ interval, aborted }) => [interval, aborted])))
    .toEqual([["1d", true], ["1d", true], ["15min", false]]);
  await open("MSFT");
  await expect.poll(() => page.evaluate(() => window.controlledChart.streams.map(({ conid, aborted }) => [conid, aborted])))
    .toEqual([[1, true], [1, true], [1, true], [2, false]]);
});

async function exerciseChartFeed(page: Page, snapshotCount: () => number) {
  const initialSnapshots = snapshotCount();
  await page.evaluate(() => {
    const { push } = window.controlledChart;
    push(0, { time: 1_900_000_000, open: 101, high: 102, low: 101, close: 102, volume: 100 });
    push(0, { time: 1_900_000_000, open: 101, high: 103, low: 101, close: 103, volume: 110 }, true);
    push(0, { time: 1_900_086_400, open: 103, high: 103, low: 103, close: 103, volume: 20 });
  });
  await expect(page.getByText("Updating", { exact: true })).toBeVisible();
  await expect(page.getByText(/includes forming candle/)).toBeVisible();
  await expect.poll(snapshotCount).toBeGreaterThan(initialSnapshots);
  await page.evaluate(() => window.controlledChart.disconnect(0));
  await expect(page.getByText("Updates unavailable", { exact: true })).toBeVisible();
  await expect.poll(() => page.evaluate(() => window.controlledChart.streams.length)).toBe(2);
  await page.evaluate(() => window.controlledChart.push(1, {
    time: 1_900_086_400, open: 103, high: 104, low: 103, close: 104, volume: 25,
  }));
  await expect(page.getByText("Updating", { exact: true })).toBeVisible();
}

if (!gateway) test("strength aligns live bars, preserves the plot on timeframe changes, and handles missing sectors", async ({ page }) => {
  await installChartStreamFixture(page);
  const open = Date.parse("2026-11-27T14:30:00Z") / 1000;
  let release = () => {};
  const hold = new Promise<void>((resolveDelay) => { release = resolveDelay; });
  await installStrengthSnapshotFixture(page, open, hold);
  try {
    await page.goto(`${baseURL}/ideas`);
    await page.getByRole("combobox", { name: /^(Search ticker|Change symbol)$/ }).fill("NVDA");
    await page.getByRole("combobox", { name: /^(Search ticker|Change symbol)$/ }).press("Enter");
    await page.getByRole("button", { name: "Compare", exact: true }).click();
    const timeframe = page.getByLabel("Strength timeframe");
    await expect(timeframe.getByRole("option")).toHaveCount(9);
    const market = page.locator(".strength-card").filter({ hasText: "Market · SPY" });
    await expect(market).toContainText("In line");
    await expect.poll(() => page.evaluate(() => window.controlledChart.streams.filter((s) => s.interval === "1min").map((s) => s.conid).sort())).toEqual([1, 10, 20]);
    const next = open + 60;
    await pushStrengthBar(page, 1, strengthFixtureCandle(next, 103));
    await expect(market).toContainText("In line");
    await pushStrengthBar(page, 10, strengthFixtureCandle(next, 101));
    await expect(market).toContainText("+2.00 pts since the open");
    await expect(market).toContainText("forming");
    await page.getByLabel("Benchmark on chart", { exact: true }).selectOption("sector");
    await expect(page.getByRole("img", { name: /NVDA and SMH/ })).toBeVisible();
    const canvas = await page.locator(".strength-chart canvas").first().elementHandle();
    await timeframe.selectOption("15min");
    await expect(page.getByRole("status").filter({ hasText: "Loading NVDA · 15 minutes" })).toBeVisible();
    expect(await canvas?.evaluate((node) => node.isConnected)).toBe(true);
    release();
    await expect(page.getByText("Regular session · 2026-11-27 · ET · 15 minutes")).toBeVisible();
    expect(await canvas?.evaluate((node) => node.isConnected)).toBe(true);
    await page.getByLabel("Compare stock").selectOption("3");
    await expect(page.getByText("No verified sector benchmark.")).toBeVisible();
    await expect(page.getByLabel("Benchmark on chart", { exact: true }).locator("option[value=sector]")).toBeDisabled();
    await expect(page.getByRole("img", { name: /NEW and SPY/ })).toBeVisible();
  } finally {
    release();
  }
});

async function pushStrengthBar(page: Page, conid: number, candle: Record<string, unknown>) {
  await page.evaluate(({ conid: id, candle: bar }) => {
    const index = window.controlledChart.streams.findIndex((stream) => stream.conid === id && stream.interval === "1min" && !stream.aborted);
    window.controlledChart.push(index, bar);
  }, { conid, candle });
}

const strengthFixtureCandle = (time: number, close: number) => ({ time, open: 100, high: Math.max(100, close), low: Math.min(100, close), close, volume: 10 });

async function installStrengthSnapshotFixture(page: Page, open: number, hold: Promise<void>) {
  const bars = (conid: number, symbol: string) => ({ conid, symbol, candles: [strengthFixtureCandle(open, 100)], issue: null });
  await page.route("http://127.0.0.1:8000/**", async (route) => {
    const url = new URL(route.request().url());
    const match = /^\/engine\/compare\/(\d+)\/snapshot$/.exec(url.pathname);
    if (match) {
      const timeframe = url.searchParams.get("timeframe");
      if (timeframe === "15min") await hold;
      const conid = Number(match[1]);
      await route.fulfill({ json: {
        timeframe, stock: bars(conid, conid === 3 ? "NEW" : "NVDA"), market: bars(10, "SPY"),
        sector: conid === 3 ? { conid: null, symbol: null, candles: [], issue: "No verified sector benchmark." } : bars(20, "SMH"),
        session: { date: "2026-11-27", open, close: open + 210 * 60, is_open: true },
      } });
      return;
    }
    const headers: Record<string, string> = { ...route.request().headers(), "x-orbit-session": secret };
    delete headers.origin;
    await route.fulfill({ response: await route.fetch({ url: `${apiURL}${url.pathname}${url.search}`, headers }) });
  });
}

if (!gateway) test("Ideas pauses offline, keeps published leaders, and resumes market and setups automatically", async ({ page }) => {
  await installChartStreamFixture(page);
  const session = await installIdeasMarketFixture(page);
  await page.goto(`${baseURL}/ideas`);
  const market = page.getByRole("region", { name: "Market overview" });
  const setups = page.getByRole("region", { name: "Matching tickers" });
  await expect(market.getByText("Broker disconnected", { exact: true })).toBeVisible();
  await expect(market.getByRole("link", { name: "Paper broker connection" })).toHaveAttribute("href", "/settings");
  await expect(setups.getByText("Scan paused until the paper broker connects.")).toBeVisible();
  await expect(setups.getByText(/checked|No matches/)).toHaveCount(0);
  expect(session.marketReads).toBe(0);
  expect(session.analysisReads).toBe(0);
  await checkSavedLeaders(page);
  await page.getByRole("button", { name: "Setups", exact: true }).click();

  session.connected = true;
  await expect(market.getByText("Completed session · 2026-11-27")).toBeVisible({ timeout: 12_000 });
  await expect(setups.getByText(/^0 matches · 0 of \d+ checked$/)).toBeVisible();
  await expect(setups.getByText("There isn’t enough price data to evaluate these tickers.")).toBeVisible();
  await expect(setups.getByText(/No matches among/)).toHaveCount(0);
  await expect(market.getByRole("button", { name: "Refresh market" })).toHaveCount(0);
  await pushMarketFixturePrice(page);
  await expect(market.getByText("$602.45", { exact: true })).toBeVisible();

  await expect(market.getByText("Completed session · 2026-11-30")).toBeVisible({ timeout: 15_000 });
  await expect(setups.getByRole("article", { name: "NVDA", exact: true })).toBeVisible();
  session.connected = false;
  await expect(market.getByText("Broker disconnected", { exact: true })).toBeVisible({ timeout: 12_000 });
  await expect(setups.getByText(/Last checked/)).toBeVisible();
  await expect(setups.getByRole("article", { name: "NVDA", exact: true })).toBeVisible();
  await expect.poll(() => page.evaluate(() => window.controlledChart.streams.every((stream) => stream.aborted))).toBe(true);
  await page.getByRole("button", { name: "Alerts", exact: true }).click();
  await expect(page.getByText("Alert checks are waiting for IBKR")).toBeVisible();
  await expect(page.getByRole("region", { name: "Alert rules" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Recent hits" })).toBeVisible();
  await page.getByRole("button", { name: "Leaders", exact: true }).click();
  await page.getByRole("button", { name: "Open NVDA chart", exact: true }).click();
  const chart = page.getByRole("region", { name: "NVDA chart and plan" });
  const draft = chart.getByRole("button", { name: "Draft a plan", exact: true });
  const alert = chart.getByRole("button", { name: "Price alert", exact: true });
  await expect(chart.getByText("Connect IBKR to load the NVDA chart")).toBeVisible();
  await expect(chart.getByRole("link", { name: "Paper broker settings" })).toHaveAttribute("href", "/settings#paper-broker");
  await expect(draft).toHaveCount(0);
  await expect(alert).toHaveCount(0);
  session.connected = true;
  await expect(draft).toBeVisible({ timeout: 12_000 });
  await expect(alert).toBeVisible();
  await draft.click();
  session.connected = false;
  await expect(chart.getByText(/Last available/)).toBeVisible({ timeout: 12_000 });
  await expect(alert).toHaveCount(0);
  await expect(chart.getByRole("form", { name: "Draft a stock plan" })).toBeVisible();
});

async function checkSavedLeaders(page: Page) {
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
  await page.getByRole("button", { name: "Show pro details" }).click();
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

async function installIdeasMarketFixture(page: Page) {
  const session = { connected: false, marketReads: 0, analysisReads: 0 };
  let reconcileAt = 0;
  await page.route("http://127.0.0.1:8000/**", async (route) => {
    const url = new URL(route.request().url());
    if (!session.connected && /^\/engine\/chart\/\d+$/.test(url.pathname)) {
      return route.fulfill({ status: 503, json: { detail: "Paper broker disconnected" } });
    }
    const headers: Record<string, string> = { ...route.request().headers(), "x-orbit-session": secret };
    delete headers.origin;
    const response = await route.fetch({ url: `${apiURL}${url.pathname}${url.search}`, headers });
    if (url.pathname === "/broker/status") {
      const body = await response.json();
      return route.fulfill({ json: { ...body, connected: session.connected, adapter_state: session.connected ? "connected" : "disconnected" } });
    }
    if (url.pathname === "/market/assessment") {
      session.marketReads++;
      reconcileAt ||= Date.now() + 7_000;
      const body = await response.json();
      const first = Date.now() < reconcileAt;
      const date = first ? "2026-11-27" : "2026-11-30";
      const indices = body.indices.map((item: { symbol: string }, i: number) => ({ ...item, conid: 10 + i, session_date: date }));
      return route.fulfill({ json: { ...body, status: "complete", indices, evidence_session: date,
        next_reconcile_at: new Date(first ? reconcileAt : reconcileAt + 3_600_000).toISOString() } });
    }
    if (url.pathname.startsWith("/engine/analysis/")) {
      session.analysisReads++;
      if (Date.now() < reconcileAt) return route.fulfill({ json: {
        conid: Number(url.pathname.split("/").pop()), source: "tws", coverage: { daily: 0, weekly: 0, ath: "unknown" },
        indicators: {}, playbooks: ["lpb", "bo", "bor", "ath", "orb"].map((id) => ({ id, match: false, rules: [] })),
      } });
    }
    if (url.pathname === "/engine/candidates") {
      const body = await response.json();
      return route.fulfill({ json: { ...body, rs: { ...body.rs, status: "stale", source_published_at: "2026-11-11T03:04:36Z" } } });
    }
    return route.fulfill({ response });
  });
  return session;
}

async function pushMarketFixturePrice(page: Page) {
  await expect.poll(() => page.evaluate(() => window.controlledChart.streams.filter((stream) => !stream.aborted).length)).toBe(3);
  await page.evaluate(() => {
    const stream = window.controlledChart.streams.findIndex((item) => item.conid === 10 && item.interval === "1min" && !item.aborted);
    window.controlledChart.push(stream, { time: Date.parse("2026-11-27T15:20:00Z") / 1000, open: 601, high: 603, low: 600, close: 602.45, volume: 100 });
  });
}
