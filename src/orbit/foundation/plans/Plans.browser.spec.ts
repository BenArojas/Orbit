import { test, expect } from "@playwright/test";
import { createServer, get, type Server } from "node:http";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { extname, resolve } from "node:path";
import { spawn, type ChildProcess } from "node:child_process";
import type { AddressInfo } from "node:net";

let server: Server, backend: ChildProcess, baseURL: string, apiURL: string, directory: string;
const headers = { "X-Orbit-Session": "ideas-fixture-session-only" };
test.beforeAll(async () => {
  directory = await mkdtemp("/private/tmp/orbit-plans-test-");
  backend = spawn("backend/.venv/bin/python", ["backend/tests/plans_fixture.py", `${directory}/plans.db`], { stdio: ["ignore", "pipe", "pipe"] });
  let errors = "";
  backend.stderr?.on("data", (chunk) => { errors += String(chunk); });
  apiURL = await new Promise<string>((done, reject) => {
    backend.once("error", reject); backend.once("exit", () => reject(new Error(errors)));
    backend.stdout?.once("data", (chunk) => done(`http://127.0.0.1:${JSON.parse(String(chunk)).port}`));
  });
  const root = resolve("dist");
  const types: Record<string, string> = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".woff2": "font/woff2" };
  server = createServer(async (request, response) => {
    if (request.url?.startsWith("/engine/plans/") && request.url.includes("/watch-stream?")) {
      const stream = get(`${apiURL}${request.url}`, { headers }, (upstream) => {
        response.writeHead(upstream.statusCode ?? 502, upstream.headers);
        upstream.pipe(response);
      });
      stream.on("error", () => response.destroy());
      response.on("close", () => stream.destroy());
      return;
    }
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
    await stopped; clearTimeout(timer);
  }
  if (directory) await rm(directory, { recursive: true, force: true });
});

test("Plans covers drafting, shared risk, trusted hold submission, recovery, guardrail cancel and options", async ({ page, request }) => {
  const errors: string[] = [], mutations: string[] = [];
  let failPreview = false, failSave = false;
  page.on("pageerror", (error) => errors.push(error.message));
  await page.addInitScript(() => {
    const request = window.fetch.bind(window);
    window.fetch = (input, init) => {
      if (typeof input === "string" && input.includes("/watch-stream?")) {
        const url = new URL(input);
        return request(url.pathname + url.search, init);
      }
      return request(input, init);
    };
  });
  await expect.poll(async () => {
    try { return (await request.get(`${apiURL}/settings`, { headers })).status(); } catch { return 0; }
  }).toBe(200);
  await page.route("http://127.0.0.1:8000/**", async (route) => {
    const url = new URL(route.request().url());
    if (route.request().method() !== "GET") mutations.push(url.pathname);
    if (failPreview && url.pathname.endsWith("/preview")) return route.fulfill({ status: 503, json: { detail: { message: "Gateway unavailable; nothing was sent." } } });
    if (failSave && url.pathname.endsWith("/revisions")) return route.fulfill({ status: 503, json: { detail: { message: "Draft was not saved." } } });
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

  await page.goto(`${baseURL}/plans`);
  await page.getByRole("button", { name: "New plan", exact: true }).click();
  await page.getByLabel("Plan stock ticker", { exact: true }).fill("NVDA");
  await page.getByRole("button", { name: "Resolve stock", exact: true }).click();
  await expect(page.getByLabel("Contract ID", { exact: true })).toHaveValue("1");
  await page.getByLabel("Entry limit", { exact: true }).fill("18.90");
  await page.getByLabel("Breakout trigger (optional)", { exact: true }).fill("18.85");
  await page.getByLabel("Protective stop", { exact: true }).fill("18.05");
  await page.getByLabel("Plan targets", { exact: true }).fill("19.85,20.85");
  await expect(page.getByText("Planned risk $499.80", { exact: true })).toBeVisible();
  await expect(page.getByText("588 shares / contracts", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Review draft", exact: true }).click();
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page.getByRole("button", { name: "Check preflight before placing", exact: true })).toBeDisabled();
  await page.getByRole("button", { name: "Watch it", exact: true }).click();
  await expect(page.getByRole("region", { name: "Plans you're watching", exact: true }).getByRole("article")).toHaveCount(1);
  await page.reload();
  await expect(page.getByRole("button", { name: "Stop watching", exact: true })).toBeVisible();
  const watchPrice = page.getByRole("region", { name: "Watch price" });
  await expect(watchPrice).toContainText("At your entry reference");
  await request.post(`${apiURL}/fixture/broker`, { headers, data: { ask: 18.91 } });
  await expect(watchPrice).toContainText("Past your entry limit");
  await request.post(`${apiURL}/fixture/broker`, { headers, data: { ask: 18.89 } });
  await request.post(`${apiURL}/fixture/broker`, { headers, data: { connected: false } });
  await expect(watchPrice).toContainText("Price unavailable");
  await expect(watchPrice).not.toContainText("At your entry reference");
  await request.post(`${apiURL}/fixture/broker`, { headers, data: { connected: true } });
  await expect(watchPrice).toContainText("At your entry reference");
  await page.getByRole("button", { name: "Check preflight", exact: true }).click();
  await expect(page.getByText(/Preflight checks passed\. Hold 0\.4 s/)).toBeVisible();
  // Short hold (<400 ms) must not submit.
  const armBtn = page.getByRole("button", { name: "Arm breakout", exact: true });
  await holdButton(armBtn, 150);
  await expect(page.getByRole("region", { name: "Paper order status" })).toHaveCount(0);

  await page.getByRole("button", { name: "Edit plan", exact: true }).click();
  await page.getByLabel("Risk budget", { exact: true }).fill("250");
  await expect(page.locator(".plan-editor").getByText("294 shares / contracts", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Review draft", exact: true }).click();
  await expect(page.locator(".plan-review")).toContainText('"500" → "250"');
  await page.getByRole("button", { name: "Accept revision", exact: true }).click();
  await expect(page.getByText(/Revision 3/)).toBeVisible();
  await expect(page.getByRole("region", { name: "Preflight console" })).toHaveCount(0);
  const saved = (await (await request.get(`${apiURL}/engine/plans`, { headers })).json()).items[0];
  const history = await (await request.get(`${apiURL}/engine/plans/${saved.id}`, { headers })).json();
  expect(history.revisions.map((r: { revision: number }) => r.revision)).toEqual([1, 2, 3]);
  const stale = await request.post(`${apiURL}/engine/plans/${saved.id}/revisions`, { headers, data: { based_on: 1, accept: true, draft: saved.draft } });
  expect(stale.status()).toBe(409);
  await page.getByRole("button", { name: "Edit plan", exact: true }).click();
  await page.getByLabel("Entry limit", { exact: true }).fill("18.86");
  await page.getByRole("button", { name: "Review draft", exact: true }).click();
  await page.getByRole("button", { name: "Accept revision", exact: true }).click();
  await page.getByRole("button", { name: "Check preflight", exact: true }).click();
  await expect(page.getByText("Price is above your entry limit. Do not chase.", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Blocked by guardrails", exact: true })).toBeDisabled();

  failPreview = true;
  await page.getByRole("button", { name: "Check preflight", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveText("Gateway unavailable; nothing was sent.");
  await expect(page.getByRole("region", { name: "Preflight console" })).toHaveCount(0);
  await page.getByRole("button", { name: "Edit plan", exact: true }).click();
  await page.getByLabel("Risk budget", { exact: true }).fill("300");
  await page.getByRole("button", { name: "Review draft", exact: true }).click();
  failSave = true;
  await page.getByRole("button", { name: "Accept revision", exact: true }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Draft was not saved." })).toBeVisible();
  await expect(page.getByLabel("Risk budget", { exact: true })).toHaveValue("300");
  const unchanged = await (await request.get(`${apiURL}/engine/plans/${saved.id}`, { headers })).json();
  expect(unchanged.revision).toBe(4);
  expect(unchanged.draft.risk_budget).toBe("250");
  await page.getByRole("button", { name: "Close editor", exact: true }).click();
  failSave = false; failPreview = false;

  // Add intraday stock + long single-leg call option, resize all 3 together via shared risk.
  await request.post(`${apiURL}/engine/plans`, { headers, data: { ...unchanged.draft, horizon: "intraday", entry: "18.90", watching: false } });
  await page.getByRole("button", { name: "New plan", exact: true }).click();
  await page.getByLabel("Instrument", { exact: true }).selectOption("option");
  await page.getByLabel("Option underlying ticker", { exact: true }).fill("NVDA");
  await page.getByRole("button", { name: "Load option expirations", exact: true }).click();
  await expect(page.getByLabel("Option expiry", { exact: true })).toBeEnabled();
  await page.getByLabel("Option expiry", { exact: true }).selectOption("20261218");
  await expect(page.getByLabel("Option strike", { exact: true })).toBeEnabled();
  await page.getByLabel("Option strike", { exact: true }).selectOption("20");
  await page.getByRole("button", { name: "Use this call", exact: true }).click();
  await expect(page.getByLabel("Contract ID", { exact: true })).toHaveValue("2");
  await page.getByLabel("Option premium limit", { exact: true }).fill("2.50");
  await page.getByLabel("Risk budget", { exact: true }).fill("250");
  await expect(page.locator(".plan-editor").getByText("1 shares / contracts", { exact: true })).toBeVisible();
  await page.getByLabel("Option right", { exact: true }).selectOption("put");
  await expect(page.getByLabel("Contract ID", { exact: true })).toHaveValue("");
  await expect(page.getByRole("button", { name: "Review draft", exact: true })).toBeDisabled();
  await page.getByRole("button", { name: "Use this put", exact: true }).click();
  await expect(page.getByLabel("Contract ID", { exact: true })).toHaveValue("3");
  await page.getByLabel("Option right", { exact: true }).selectOption("call");
  await page.getByRole("button", { name: "Use this call", exact: true }).click();
  await page.getByRole("button", { name: "Review draft", exact: true }).click();
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await page.getByRole("button", { name: "Reload plans", exact: true }).click();
  const shared = page.getByRole("region", { name: "Shared risk sizing" });
  await shared.getByLabel("Size swing stock 1 together", { exact: true }).check();
  await shared.getByLabel("Size intraday stock 1 together", { exact: true }).check();
  await shared.getByLabel("Size swing option 2 together", { exact: true }).check();
  await expect(shared.getByText("2 contracts", { exact: true })).toBeVisible();
  await expect(shared.getByText("588 shares", { exact: true })).toBeVisible();
  await shared.getByLabel("Shared risk budget", { exact: true }).fill("100");
  await expect(shared.getByText("0 contracts", { exact: true })).toBeVisible();
  await shared.getByLabel("Shared risk budget", { exact: true }).fill("500");
  await expect(shared.getByText("2 contracts", { exact: true })).toBeVisible();
  await shared.getByRole("button", { name: "Review risk changes", exact: true }).click();
  await shared.getByRole("button", { name: "Accept risk revisions", exact: true }).click();
  await expect(shared.getByRole("checkbox", { checked: true })).toHaveCount(0);

  // Trusted 400 ms hold arms intraday stock plan -> disconnect shows truthful status -> reconnect -> guardrail auto-cancels.
  const draftSection = page.getByRole("region", { name: "Draft plans", exact: true });
  const stockCard = draftSection.locator("article").filter({ hasText: "Intraday · Stock · contract 1" });
  await stockCard.getByRole("button", { name: "Check preflight", exact: true }).click();
  await holdButton(stockCard.getByRole("button", { name: "Arm breakout", exact: true }), 460);
  await expect(stockCard.getByRole("heading", { name: "Armed at IBKR paper account" })).toBeVisible();

  // Simulate Gateway disconnect -> truthful disconnected status, cancel disabled.
  await request.post(`${apiURL}/fixture/broker`, { headers, data: { connected: false } });
  await stockCard.getByRole("button", { name: "Refresh order status", exact: true }).click();
  await expect(stockCard.getByRole("heading", { name: /Gateway disconnected/ })).toBeVisible();
  await expect(stockCard.getByRole("button", { name: "Cancel unavailable while disconnected" })).toBeDisabled();

  // Reconnect -> reconciled back to armed -> tighten max_risk guardrail -> auto-canceled!
  await request.post(`${apiURL}/fixture/broker`, { headers, data: { connected: true } });
  await stockCard.getByRole("button", { name: "Refresh order status", exact: true }).click();
  await expect(stockCard.getByRole("heading", { name: "Armed at IBKR paper account" })).toBeVisible();
  await request.put(`${apiURL}/engine/guardrails`, { headers, data: { max_risk: "300" } });
  await page.getByRole("button", { name: "Reload plans", exact: true }).click();
  await expect(stockCard.getByRole("heading", { name: "Canceled by guardrail" })).toBeVisible();
  await request.put(`${apiURL}/engine/guardrails`, { headers, data: { max_risk: "600" } });

  // Supported long single-leg option submission via trusted 400 ms hold, then one-click cancel.
  const optionCard = draftSection.locator("article").filter({ hasText: "Swing · Option · contract 2" });
  await expect(optionCard).toContainText("Manual exit only; no bracket, automatic stop, or automatic target.");
  await optionCard.getByRole("button", { name: "Check preflight", exact: true }).click();
  await holdButton(optionCard.getByRole("button", { name: "Place long option", exact: true }), 460);
  await expect(optionCard.getByRole("heading", { name: "Armed at IBKR paper account" })).toBeVisible();
  await optionCard.getByRole("button", { name: "Cancel armed entry", exact: true }).click();
  await expect(optionCard.getByRole("heading", { name: "Armed entry canceled" })).toBeVisible();

  const brokerStats = await (await request.post(`${apiURL}/fixture/broker`, { headers, data: {} })).json();
  expect(brokerStats.placed_count).toBe(2);
  // Two independent stock entry lots (two targets) + one single-leg option entry.
  expect(brokerStats.canceled_count).toBe(3);

  for (const theme of ["light", "dark"]) {
    if (await page.locator(".plan-agent-shell").getAttribute("data-theme") !== theme) await page.getByRole("button", { name: "Toggle theme", exact: true }).click();
    for (const width of [1024, 1280, 1440, 1920]) {
      await page.setViewportSize({ width, height: 1100 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth &&
        [...document.querySelectorAll("main, .workspace-content, .foundation-card")].every((el) => el.scrollWidth <= el.clientWidth + 1))).toBe(true);
    }
  }
  expect(mutations.every((path) => /^\/engine\/(size|risk-preview|risk-revisions|guardrails\/check-armed|plans(?:\/[^/]+\/(?:preview|revisions|submit|cancel-entry))?)$/.test(path) || path === "/settings/theme_mode")).toBe(true);
  expect(errors).toEqual([]);
});
