import { test, expect } from "@playwright/test";
import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { mkdtemp, rm } from "node:fs/promises";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { readReport, quoteReport, submitReport, summarizeMs } from "./phase9-report.mjs";

const api = "http://127.0.0.1:8000";
const web = "http://localhost:1420";
const manual = process.env.ORBIT_PHASE9_MANUAL === "1";
const limit = Number(process.env.ORBIT_PHASE9_SAMPLES ?? 10);

async function requireFreePort(port, host = "127.0.0.1") {
  const server = createServer();
  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(port, host, () => server.close(resolve));
  });
}

function launch(command, args, env = {}) {
  const child = spawn(command, args, { env: { ...process.env, ...env }, stdio: "ignore" });
  let error;
  child.on("error", (failure) => { error = failure; });
  return {
    check() { if (error || child.exitCode != null) throw new Error(`${command} did not start`); },
    async stop() {
      if (!child.pid || child.exitCode != null || child.signalCode) return;
      const done = new Promise((resolve) => child.once("exit", resolve));
      const kill = setTimeout(() => child.kill("SIGKILL"), 5000);
      child.kill("SIGTERM");
      await done;
      clearTimeout(kill);
    },
  };
}

async function ready(url, process) {
  await expect.poll(async () => {
    process.check();
    try { return (await fetch(url, { signal: AbortSignal.timeout(1000) })).ok; }
    catch { return false; }
  }, { timeout: 20_000 }).toBe(true);
}

async function calibrate(page, secret) {
  return page.evaluate(async ({ api, secret }) => {
    const rows = [];
    for (let i = 0; i < 12; i++) {
      const start = performance.now();
      const response = await fetch(`${api}/engine/latency/clock`, { headers: { "X-Orbit-Session": secret } });
      const { monotonic_ms } = await response.json();
      const end = performance.now();
      rows.push({ offset: monotonic_ms - (start + end) / 2, uncertainty: (end - start) / 2 });
    }
    return rows.sort((a, b) => a.uncertainty - b.uncertainty)[0];
  }, { api, secret });
}

async function instrumentBrowser(page, secret) {
  await page.addInitScript((credential) => {
    Object.defineProperty(window, "isTauri", { value: true });
    window.__TAURI_INTERNALS__ = { invoke: async (command) => {
      if (command === "sidecar_session") return credential;
      throw new Error("Native IPC unavailable in the Phase 9 browser");
    } };
    performance.mark("orbit-latency-enabled");
  }, secret);
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Network.enable");
  const starts = new Map(), options = [];
  cdp.on("Network.requestWillBeSent", (event) => {
    if (event.request.method === "OPTIONS" && new URL(event.request.url).pathname.startsWith("/engine/")) {
      starts.set(event.requestId, event.timestamp);
    }
  });
  cdp.on("Network.loadingFinished", ({ requestId, timestamp }) => {
    if (starts.has(requestId)) options.push((timestamp - starts.get(requestId)) * 1000);
    starts.delete(requestId);
  });
  return options;
}

async function preflightProbe(page, secret) {
  return page.evaluate(async ({ api, secret }) => {
    const samples = [];
    for (let i = 0; i < 10; i++) {
      const start = performance.now();
      const response = await fetch(`${api}/engine/latency/clock?probe=a`, {
        method: "GET", headers: { "X-Orbit-Session": secret, "Content-Type": "application/json" },
      });
      if (!response.ok) throw new Error("Clock probe failed");
      await response.json();
      samples.push(performance.now() - start);
    }
    return samples;
  }, { api, secret });
}

async function apiCall(secret, path, body) {
  const start = performance.now();
  const response = await fetch(`${api}${path}`, {
    method: body ? "POST" : "GET", signal: AbortSignal.timeout(45_000),
    headers: { "X-Orbit-Session": secret, "Content-Type": "application/json" }, body: body && JSON.stringify(body),
  });
  return { status: response.status, json: await response.json(), elapsed: performance.now() - start,
    trace: JSON.parse(response.headers.get("x-orbit-latency") ?? "null") };
}

async function seedWatch(secret) {
  const symbol = process.env.ORBIT_PHASE9_SYMBOL ?? "SPY";
  const contract = await apiCall(secret, `/market/conid/${encodeURIComponent(symbol)}?sec_type=STK`);
  expect(contract.status).toBe(200);
  const plan = await apiCall(secret, "/engine/plans", {
    conid: contract.json.conid, instrument: "stock", entry: "1.00", stop: "0.90",
    trigger: null, targets: ["1.10"], horizon: "swing", risk_budget: "0.10", watching: true,
  });
  expect(plan.status).toBe(200);
  return { id: plan.json.id, revision: plan.json.revision, symbol };
}

async function collectReads(secret, plan) {
  const path = `/engine/plans/${plan.id}`;
  const snapshot = await apiCall(secret, `${path}/watch-status`);
  const previews = [];
  for (let i = 0; i < 3; i++) previews.push(await apiCall(secret, `${path}/preview`, { revision: plan.revision }));
  return { snapshot_ms: snapshot.elapsed, snapshot_status: snapshot.json.status ?? snapshot.status,
    preview_ms: summarizeMs(previews.map((row) => row.elapsed)),
    preview_status: previews.map(({ status, json }) => ({ status, blocks: json.blocks ?? [] })),
    read_ms: readReport(previews.flatMap(({ trace }) => trace ? [trace.read_ms] : [])) };
}

function collectSubmits(page) {
  const rows = [];
  const statuses = [];
  page.on("response", async (response) => {
    if (!response.url().endsWith("/submit") || response.request().method() !== "POST") return;
    statuses.push(response.status());
    const header = await response.headerValue("x-orbit-latency");
    const planId = new URL(response.url()).pathname.split("/").at(-2);
    const mark = await page.evaluate((id) => performance.getEntriesByName("orbit-submit-authorized")
      .findLast((entry) => entry.detail === id)?.startTime, planId);
    if (header && mark != null) rows.push({ mark, trace: JSON.parse(header) });
  });
  return { rows, statuses };
}

async function collect(page, secret) {
  const options = await instrumentBrowser(page, secret);
  const submits = collectSubmits(page);
  const connection = await apiCall(secret, "/broker/connect", { port: 4002 });
  expect(connection.json.connected).toBe(true);
  const plan = await seedWatch(secret);
  await page.goto(`${web}/plans`);
  await expect(page.getByRole("region", { name: "Watch price" })).toBeVisible();
  const clock = await calibrate(page, secret);
  const priorOptions = options.length;
  const probe = await preflightProbe(page, secret);
  const quoteMarks = () => page.evaluate(() => performance.getEntriesByName("orbit-watch-paint").map((mark) => ({ startTime: mark.startTime, detail: mark.detail })));
  const quoteDone = expect.poll(async () => (await quoteMarks()).length, { timeout: 14_000 }).toBeGreaterThanOrEqual(limit);
  let sampleTargetMet = true;
  await quoteDone.catch(() => { sampleTargetMet = false; });
  const quotes = quoteReport(await quoteMarks(), clock.offset);
  const reads = await collectReads(secret, plan);
  if (manual) {
    console.log("Use the headed browser to create and submit approved paper plans manually. The $1 watch plan is diagnostic only.");
    await expect.poll(() => submits.rows.filter(({ trace }) => trace.to_place_ms != null).length, { timeout: 120_000 })
      .toBeGreaterThanOrEqual(limit).catch(() => {});
  }
  return { symbol: plan.symbol, clock, sampleTargetMet, quotes, reads,
    parallel_preview: process.env.ORBIT_LATENCY_PARALLEL_READS === "1",
    options_ms: summarizeMs(options), probe_options: options.length - priorOptions,
    cors_probe_round_trip_ms: summarizeMs(probe), submit_statuses: submits.statuses,
    ...submitReport(submits.rows, clock.offset) };
}

test("fresh Phase 9 paper Gateway run (hands off order controls)", async ({ page }) => {
  if (!Number.isInteger(limit) || limit < 1 || limit > 1000) throw new Error("Invalid sample count");
  await Promise.all([requireFreePort(8000), requireFreePort(1420, "::1")]);
  const directory = await mkdtemp(join(tmpdir(), "orbit-phase9-"));
  const secret = randomBytes(32).toString("hex");
  const sidecar = launch("backend/.venv/bin/python", ["-m", "uvicorn", "main:app", "--app-dir", "backend", "--host", "127.0.0.1", "--port", "8000"], {
    SQLITE_DB_PATH: join(directory, "latency.db"), ORBIT_SESSION_SECRET: secret,
    ORBIT_LATENCY_BENCHMARK: "1", PARALLAX_REQUEST_LOG: "0",
  });
  const frontend = launch("node_modules/.bin/vite", ["preview", "--host", "::1", "--port", "1420", "--strictPort"]);
  try {
    await Promise.all([ready(`${api}/health`, sidecar), ready("http://[::1]:1420", frontend)]);
    console.log(JSON.stringify(await collect(page, secret), null, 2));
  } finally {
    await Promise.all([sidecar.stop(), frontend.stop()]);
    await rm(directory, { recursive: true, force: true });
  }
});
