import { test, expect } from "@playwright/test";
import { createServer, type Server } from "node:http";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { extname, resolve } from "node:path";
import { spawn, type ChildProcess } from "node:child_process";
import type { AddressInfo } from "node:net";

let server: Server, backend: ChildProcess, baseURL: string, apiURL: string, directory: string;
const headers = { "X-Orbit-Session": "ideas-fixture-session-only" };
test.beforeAll(async () => {
  directory = await mkdtemp("/private/tmp/orbit-review-test-");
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
  await stopBackend();
  if (directory) await rm(directory, { recursive: true, force: true });
});

async function startBackend() {
  backend = spawn("backend/.venv/bin/python", ["backend/tests/review_fixture.py", `${directory}/review.db`], { stdio: ["ignore", "pipe", "pipe"] });
  let errors = "";
  backend.stderr?.on("data", (chunk) => { errors += String(chunk); });
  apiURL = await new Promise<string>((done, reject) => {
    backend.once("error", reject); backend.once("exit", () => reject(new Error(errors)));
    backend.stdout?.once("data", (chunk) => done(`http://127.0.0.1:${JSON.parse(String(chunk)).port}`));
  });
}

async function stopBackend() {
  if (backend && backend.exitCode == null) {
    const stopped = new Promise<void>((done) => backend.once("exit", () => done()));
    backend.kill("SIGTERM");
    const timer = setTimeout(() => backend.kill("SIGKILL"), 5000);
    await stopped; clearTimeout(timer);
  }
}

test("Review preserves stories, results and unmatched activity after process restart", async ({ page, request }) => {
  await startBackend();
  await page.addInitScript((token) => {
    Object.defineProperty(window, "isTauri", { value: true });
    Object.defineProperty(window, "__TAURI_INTERNALS__", { value: {
      invoke: async (command: string) => {
        if (command === "sidecar_session") return token;
        throw new Error(`Unsupported fixture command: ${command}`);
      },
    } });
  }, headers["X-Orbit-Session"]);
  let fail = false;
  await page.route("http://127.0.0.1:8000/**", async (route) => {
    const url = new URL(route.request().url());
    if (fail && url.pathname === "/engine/review") return route.fulfill({ status: 503, json: {} });
    const forwarded = { ...route.request().headers(), "x-orbit-session": headers["X-Orbit-Session"] };
    const outgoing: Record<string, string> = forwarded;
    delete outgoing.origin;
    await route.fulfill({ response: await route.fetch({ url: `${apiURL}${url.pathname}${url.search}`, headers: outgoing }) });
  });
  const review = () => page.goto(`${baseURL}/review`);
  const control = async (path: string) => {
    await expect.poll(async () => {
      try { return (await request.get(`${apiURL}/settings`, { headers })).ok(); }
      catch { return false; }
    }).toBe(true);
    expect((await request.post(`${apiURL}/fixture/${path}`, { headers })).ok()).toBe(true);
  };
  await expect.poll(async () => {
    try { return (await request.get(`${apiURL}/settings`, { headers })).ok(); }
    catch { return false; }
  }).toBe(true);
  await review();
  await expect(page.getByText(/Connect an account to view Review/)).toBeVisible();
  await control("review/baseline");
  await review();
  await expect(page.getByText(/No Orbit trade stories yet/)).toBeVisible();
  await expect(page.getByText(/There are no closed-trade statistics to share yet/)).toBeVisible();
  await control("review/pending");
  await control("review/replay");
  await review();
  await verifyJournal(page);
  await control("account/U999999/4001");
  await expect(page.getByRole("main").getByText("Live account", { exact: true })).toBeVisible({ timeout: 10_000 });
  await expect(page.getByRole("article", { name: "NVDA · Stock", exact: true })).toHaveCount(0);
  await expect(page.getByText(/No Orbit trade stories yet/)).toBeVisible();
  await stopBackend();
  await startBackend();
  await control("review/replay");
  await control("review/replay");
  await review();
  await verifyJournal(page);
  await verifyLayout(page);
  await control("memory/0");
  await review();
  await expect(page.getByText("Level 0. No trade history or statistics are sent.")).toBeVisible();
  fail = true;
  await review();
  await expect(page.getByRole("alert")).toHaveText("Review is unavailable. Try again.");
  fail = false;
  await page.getByRole("button", { name: "Retry review" }).click();
  await expect(page.getByText("Level 0. No trade history or statistics are sent.")).toBeVisible();
});

async function verifyJournal(page: import("@playwright/test").Page) {
  const story = page.getByRole("article", { name: "NVDA · Stock", exact: true });
  await expect(story).toContainText("$2.00");
  await story.getByRole("button", { name: /Trade timeline/ }).click();
  await expect(story.getByText("Buy fill")).toHaveCount(1);
  await expect(story.getByText("Sell fill")).toHaveCount(1);
  await expect(story.getByText("Stop tightened")).toBeVisible();
  await expect(page.getByRole("table", { name: "Playbook results" }).getByRole("row").filter({ hasText: "0.3700 R" })).toContainText("50%");
  const broker = page.getByRole("region", { name: "Broker activity" });
  const fills = broker.getByRole("button", { name: /NVDA.*1 fill/ });
  const table = broker.getByRole("table", { name: "NVDA fills" });
  await expect(table).toBeHidden();
  await fills.press("Enter");
  await expect(fills).toHaveAttribute("aria-expanded", "true");
  await expect(table).toBeVisible();
  await fills.press("Space");
  await expect(table).toBeHidden();
  await broker.getByRole("button", { name: /OTHER.*1 change/ }).click();
  await expect(broker.getByText("Unexplained position change")).toBeVisible();
  const memory = page.getByRole("table", { name: "Statistics shared with the Agent" });
  await expect(memory.locator("tbody tr")).toHaveCount(1);
  await expect(memory.locator("tbody tr > *")).toHaveText(["bo", "2", "1", "50%", "0.3700 R"]);
  await expect(page.getByText(/closed_trade_statistics/)).toHaveCount(0);
}

async function verifyLayout(page: import("@playwright/test").Page) {
  const reveal = page.locator(".review-reveal").first();
  await expect(reveal).toHaveCSS("transition-property", /grid-template-rows/);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(reveal).toHaveCSS("transition-property", "none");
  await page.emulateMedia({ reducedMotion: "no-preference" });
  for (const theme of ["light", "dark"]) {
    if (theme === "dark") await page.getByRole("button", { name: "Toggle theme" }).click();
    await expect(page.locator(".plan-agent-shell")).toHaveAttribute("data-theme", theme);
    for (const width of [1024, 1280, 1440, 1920]) {
      await page.setViewportSize({ width, height: 1000 });
      const overflowing = await page.locator("html, #workspace, .review-workspace .foundation-card")
        .evaluateAll((items) => items.filter((item) => item.scrollWidth > item.clientWidth + 1).map((item) => item.className));
      expect(overflowing, `${theme}, ${width}px`).toEqual([]);
    }
  }
}
