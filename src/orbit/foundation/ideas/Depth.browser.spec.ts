import { test, expect, type Page } from "@playwright/test";
import { createServer, type Server } from "node:http";
import { mkdtemp, mkdir, readFile, rm } from "node:fs/promises";
import { extname, resolve } from "node:path";
import { spawn, type ChildProcess } from "node:child_process";
import type { AddressInfo } from "node:net";

let server: Server;
let backend: ChildProcess;
let baseURL: string;
let apiURL: string;
let directory: string;
const secret = "ideas-fixture-session-only";
const evidence = "/private/tmp/orbit-depth-evidence";

const SAMPLE_BIDS = [
  { price: 99.96, size: 450, market_maker: "NSDQ" },
  { price: 99.95, size: 920, market_maker: "ARCA" },
  { price: 99.94, size: 310, market_maker: "BATS" },
  { price: 99.93, size: 640, market_maker: "EDGX" },
  { price: 99.92, size: 180, market_maker: "IEX" },
];
const SAMPLE_ASKS = [
  { price: 99.98, size: 260, market_maker: "ARCA" },
  { price: 99.99, size: 580, market_maker: "NSDQ" },
  { price: 100.0, size: 1200, market_maker: "BATS" },
  { price: 100.01, size: 350, market_maker: "EDGX" },
  { price: 100.02, size: 780, market_maker: "NSDQ" },
];

async function installMockEnvironment(page: Page, showLevel2Card: boolean, enableShortSelling: boolean) {
  await page.addInitScript(({ token, showL2, enableShort }) => {
    Object.defineProperty(window, "isTauri", { value: true });
    Object.defineProperty(window, "__TAURI_INTERNALS__", {
      value: {
        invoke: async (command: string) => {
          if (command === "sidecar_session") return token;
          throw new Error(`Unsupported fixture command: ${command}`);
        },
      },
    });
    if (!localStorage.getItem("orbit.ui-preferences")) localStorage.setItem(
      "orbit.ui-preferences",
      JSON.stringify({
        state: {
          proDetails: false,
          agentPinned: false,
          showLevel2Card: showL2,
          showExecutionStyle: false,
          enableShortSelling: enableShort,
          enablePyramidAdds: false,
          showRawGreeks: false,
          showExtendedHours: false,
          showPortfolioRiskMatrix: false,
        },
        version: 0,
      }),
    );

    const sockets: Array<{ url: string; sent: string[]; onopen?: () => void; onmessage?: (e: { data: string }) => void; readyState: number }> = [];
    (window as unknown as Record<string, unknown>).__depthSockets = sockets;
    const NativeWS = window.WebSocket;
    class MockWS {
      static CONNECTING = 0;
      static OPEN = 1;
      static CLOSING = 2;
      static CLOSED = 3;
      url = "";
      readyState = 0;
      sent: string[] = [];
      onopen?: () => void;
      onmessage?: (e: { data: string }) => void;
      onclose?: () => void;
      onerror?: () => void;
      constructor(url: string, protocols?: string | string[]) {
        if (!url.includes("/broker/ws")) return new NativeWS(url, protocols) as unknown as MockWS;
        this.url = url;
        sockets.push(this);
        queueMicrotask(() => {
          this.readyState = 1;
          this.onopen?.();
        });
      }
      send(data: string) { this.sent.push(data); }
      close() { this.readyState = 3; }
    }
    window.WebSocket = MockWS as unknown as typeof WebSocket;
  }, { token: secret, showL2: showLevel2Card, enableShort: enableShortSelling });
}

async function emitWs(page: Page, payload: unknown) {
  await page.evaluate((msg) => {
    const list = (window as unknown as Record<string, Array<{ onmessage?: (e: { data: string }) => void; readyState: number }>>).__depthSockets ?? [];
    const active = list[list.length - 1];
    if (active && active.readyState === 1) active.onmessage?.({ data: JSON.stringify(msg) });
  }, payload);
}

test.beforeAll(async () => {
  directory = await mkdtemp("/private/tmp/orbit-depth-test-");
  await mkdir(evidence, { recursive: true });
  backend = spawn("backend/.venv/bin/python", ["backend/tests/ideas_fixture.py", `${directory}/ideas.db`], {
    stdio: ["ignore", "pipe", "pipe"],
  });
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

test("opt-in liquidity card stays hidden by default and verifies layout A, directions, fallback, themes, narrow widths, reduced motion, and paint p95", async ({ page, request }) => {
  const pageErrors: string[] = [];
  const forbiddenMutations: string[] = [];
  let microCalls = 0;

  page.on("pageerror", (err) => pageErrors.push(err.stack ?? err.message));
  page.on("request", (req) => {
    const url = new URL(req.url());
    if (
      ["POST", "PUT", "PATCH", "DELETE"].includes(req.method()) &&
      /^\/(agent|orders|broker\/|account|portfolio|engine\/plans)/.test(url.pathname)
    ) {
      forbiddenMutations.push(`${req.method()} ${url.pathname}`);
    }
  });

  await expect.poll(async () => {
    try { return (await request.get(`${apiURL}/settings`, { headers: { "X-Orbit-Session": secret } })).status(); } catch { return 0; }
  }).toBe(200);

  await page.route("http://127.0.0.1:8000/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.startsWith("/engine/microstructure/")) {
      microCalls += 1;
      return route.fulfill({
        status: 200,
        json: {
          conid: 101,
          rvol: 1.4,
          today_volume: 1_400_000,
          avg_tod_volume: 1_000_000,
          rvol_as_of: "2026-12-13T10:15:00-05:00",
          rvol_sessions: 18,
          spread_cents: 2.0,
          spread_bps: 2.0,
          verdict: "tight",
          verdict_label: "Tight & liquid",
        },
      });
    }
    const headers: Record<string, string> = { ...route.request().headers(), "x-orbit-session": secret };
    delete headers.origin;
    const response = await route.fetch({ url: `${apiURL}${url.pathname}${url.search}`, headers });
    await route.fulfill({ response });
  });

  // 1. Default off: card is absent and opens no depth WebSocket.
  await installMockEnvironment(page, false, false);
  await page.goto(`${baseURL}/ideas`);
  await page.getByRole("combobox", { name: /^(Search ticker|Change symbol)$/ }).fill("NVDA");
  await page.getByRole("combobox", { name: /^(Search ticker|Change symbol)$/ }).press("Enter");
  await expect(page.locator(".ideas-chart-host canvas").first()).toBeVisible();
  await expect(page.locator(".microstructure-card")).toHaveCount(0);
  expect(await page.evaluate(() => ((window as unknown as Record<string, unknown[]>).__depthSockets ?? []).length)).toBe(0);

  // 2. Opt-in enabled with short selling enabled to test both directions.
  await page.evaluate(() => {
    localStorage.setItem(
      "orbit.ui-preferences",
      JSON.stringify({
        state: {
          proDetails: false,
          agentPinned: false,
          showLevel2Card: true,
          showExecutionStyle: false,
          enableShortSelling: true,
          enablePyramidAdds: false,
          showRawGreeks: false,
          showExtendedHours: false,
          showPortfolioRiskMatrix: false,
        },
        version: 0,
      }),
    );
  });
  await page.reload();
  await page.getByRole("combobox", { name: /^(Search ticker|Change symbol)$/ }).fill("NVDA");
  await page.getByRole("combobox", { name: /^(Search ticker|Change symbol)$/ }).press("Enter");
  await expect(page.locator(".ideas-chart-host canvas").first()).toBeVisible();
  await expect(page.locator(".microstructure-card")).toBeVisible();

  await expect.poll(async () =>
    page.evaluate(() => ((window as unknown as Record<string, Array<{ sent: string[] }>>).__depthSockets ?? []).some((s) => s.sent.some((m) => m.includes('"depth"')))),
  ).toBe(true);

  // Determine the conid subscribed by the UI so mocked frames match exactly.
  const subscribedConid = await page.evaluate(() => {
    const list = (window as unknown as Record<string, Array<{ sent: string[] }>>).__depthSockets ?? [];
    const depthMsg = list[list.length - 1]?.sent.find((m) => m.includes('"depth"'));
    return depthMsg ? (JSON.parse(depthMsg) as { conid: number }).conid : 0;
  });
  expect(subscribedConid).toBeGreaterThan(0);

  await emitWs(page, {
    type: "tws_quote", conid: subscribedConid, bid: 99.96, ask: 99.98, entitlement: "live",
    received_at: new Date().toISOString(), freshness: "fresh", entry_data_eligible: true,
  });
  await emitWs(page, {
    type: "tws_depth_update", conid: subscribedConid, connection_id: "fixture-session", sequence: 1,
    observed_at: new Date().toISOString(), depth_status: "ready", entitlement: "live", is_smart_depth: true,
    bids: SAMPLE_BIDS, asks: SAMPLE_ASKS,
  });

  const card = page.locator(".microstructure-card");
  await expect(card.getByText("SMART depth", { exact: true })).toBeVisible();
  await expect(card.getByText("Best bid / ask · Live quote")).toBeVisible();
  await expect(card.getByText("1.4×")).toBeVisible();
  await expect(card.locator(".micro-col")).toHaveCount(10);

  // Desktop height target ~220px.
  const cardBox = await card.boundingBox();
  expect(cardBox).not.toBeNull();
  expect(cardBox!.height).toBeLessThan(280);

  // Keyboard-readable text equivalent exists.
  await expect(card.locator("ul.sr-only li")).toHaveCount(10);

  // 3. Open Draft a plan and verify exact match (long), in-between, outside, and short direction.
  await page.getByRole("button", { name: "Draft a plan" }).click();
  const entryInput = page.getByLabel("Entry limit ($)");
  await entryInput.fill("100.00");
  await expect(card.getByText("2¢ above the ask · SMART depth")).toBeVisible();
  await expect(card.getByText("1,200 offered here")).toBeVisible();
  await expect(card.locator('.micro-col[data-entry-match="true"]')).toHaveCount(1);

  // Capture dark desktop Layout A screenshot.
  if (await page.locator(".plan-agent-shell").getAttribute("data-theme") !== "dark") {
    await page.getByRole("button", { name: "Toggle theme", exact: true }).click();
  }
  await card.screenshot({ path: `${evidence}/depth-dark-desktop.png` });

  // Capture light desktop Layout A screenshot.
  await page.getByRole("button", { name: "Toggle theme", exact: true }).click();
  await card.screenshot({ path: `${evidence}/depth-light-desktop.png` });
  await page.getByRole("button", { name: "Toggle theme", exact: true }).click();

  // In-between level.
  await entryInput.fill("99.97");
  await expect(card.getByText("No displayed order at this price")).toBeVisible();
  await expect(card.locator(".micro-between-marker")).toHaveCount(1);
  await expect(card.locator(".micro-col")).toHaveCount(10);

  // Outside visible depth.
  await entryInput.fill("101.50");
  await expect(card.getByText("Outside visible depth")).toBeVisible();

  // Short direction against best bid.
  await page.getByRole("combobox", { name: "Direction" }).selectOption("short");
  await entryInput.fill("99.95");
  await expect(card.getByText("1¢ below the bid · SMART depth")).toBeVisible();
  await expect(card.getByText("920 bid here")).toBeVisible();

  // 4. Verify zero chart remounts, zero extra RVOL calls, and event-to-paint p95 < 200ms during 30 rapid updates.
  const microCallsBeforeBurst = microCalls;
  await page.evaluate(() => {
    const canvas = document.querySelector(".ideas-chart-host canvas");
    (window as unknown as Record<string, unknown>).__chartCanvasRef = canvas;
  });
  const latenciesMs: number[] = [];
  for (let seq = 2; seq <= 31; seq += 1) {
    const dt = await page.evaluate(({ conid, s }) => new Promise<number>((resolveLatency) => {
      const start = performance.now();
      const list = (window as unknown as Record<string, Array<{ onmessage?: (e: { data: string }) => void; readyState: number }>>).__depthSockets ?? [];
      const active = list[list.length - 1];
      active.onmessage?.({
        data: JSON.stringify({
          type: "tws_depth_update",
          conid,
          connection_id: "fixture-session",
          sequence: s,
          observed_at: new Date().toISOString(),
          depth_status: "ready",
          entitlement: "live",
          is_smart_depth: true,
          bids: [{ price: 99.96, size: 400 + s, market_maker: "NSDQ" }, { price: 99.95, size: 920, market_maker: "ARCA" }],
          asks: [{ price: 99.98, size: 260 + s, market_maker: "ARCA" }, { price: 100.0, size: 1200, market_maker: "BATS" }],
        }),
      });
      const check = () => {
        const painted = Array.from(document.querySelectorAll(".micro-plot .micro-size"))
          .some(size => size.textContent === String(260 + s));
        if (painted) requestAnimationFrame(() => resolveLatency(performance.now() - start));
        else if (performance.now() - start > 500) resolveLatency(1000);
        else requestAnimationFrame(check);
      };
      requestAnimationFrame(check);
    }), { conid: subscribedConid, s: seq });
    latenciesMs.push(dt);
  }
  expect(latenciesMs.every(value => value < 1000)).toBe(true);
  latenciesMs.sort((a, b) => a - b);
  const p95 = latenciesMs[Math.min(latenciesMs.length - 1, Math.floor(latenciesMs.length * 0.95))];
  console.log(`DEPTH_BROWSER_METRICS p95_ms=${p95.toFixed(2)} max_ms=${latenciesMs[latenciesMs.length - 1].toFixed(2)} micro_calls=${microCalls}`);
  expect(p95).toBeLessThan(200);
  expect(microCalls).toBe(microCallsBeforeBurst);
  const sameCanvas = await page.evaluate(() =>
    document.querySelector(".ideas-chart-host canvas") === (window as unknown as Record<string, unknown>).__chartCanvasRef,
  );
  expect(sameCanvas).toBe(true);

  // Restore full 10-level book for narrow-width clipping check.
  await emitWs(page, {
    type: "tws_depth_update", conid: subscribedConid, connection_id: "fixture-session", sequence: 32,
    observed_at: new Date().toISOString(), depth_status: "ready", entitlement: "live", is_smart_depth: true,
    bids: SAMPLE_BIDS, asks: SAMPLE_ASKS,
  });
  await page.setViewportSize({ width: 480, height: 1000 });
  await expect(card.locator(".micro-col")).toHaveCount(6);
  await expect(card.getByText(/clipped/i)).toBeVisible();
  const noHorizontalOverflow = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
  expect(noHorizontalOverflow).toBe(true);
  await card.screenshot({ path: `${evidence}/depth-dark-narrow.png` });

  // 5. Reduced motion removes bar transition duration.
  await page.emulateMedia({ reducedMotion: "reduce" });
  const transitionDur = await card.locator(".micro-bar").first().evaluate((el) => getComputedStyle(el).transitionDuration);
  expect(transitionDur).toBe("0s");

  // 6. Quote-only fallback on entitlement denial.
  await page.setViewportSize({ width: 1440, height: 1000 });
  await emitWs(page, {
    type: "tws_quote", conid: subscribedConid, bid: 99.96, ask: 99.98, entitlement: "live",
    received_at: new Date().toISOString(), freshness: "fresh", entry_data_eligible: true,
  });
  await emitWs(page, {
    type: "tws_depth_update", conid: subscribedConid, connection_id: "fixture-session", sequence: 33,
    observed_at: null, depth_status: "unavailable", error_code: 10092, entitlement: "unavailable",
    unavailable_reason: "IBKR requires a market depth subscription for this stock.",
    is_smart_depth: true, bids: [], asks: [],
  });
  await expect(card.getByRole("heading", { name: "Level 2 unavailable" })).toBeVisible();
  await expect(card.getByText("Live quote").first()).toBeVisible();
  await card.screenshot({ path: `${evidence}/depth-quote-only.png` });

  expect(pageErrors).toEqual([]);
  expect(forbiddenMutations).toEqual([]);
});
