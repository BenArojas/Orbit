import { test, expect, type Page } from "@playwright/test";
import { createServer, type Server } from "node:http";
import { readFile } from "node:fs/promises";
import { extname, resolve } from "node:path";
import type { AddressInfo } from "node:net";

let server: Server;
let baseURL: string;
test.beforeAll(async () => {
  const root = resolve("dist");
  const mime: Record<string, string> = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css" };
  server = createServer(async (request, response) => {
    const path = new URL(request.url ?? "/", "http://localhost").pathname;
    const file = extname(path) ? resolve(root, `.${path}`) : resolve(root, "index.html");
    if (!file.startsWith(`${root}/`)) { response.writeHead(403).end(); return; }
    try {
      response.setHeader("Content-Type", mime[extname(file)] ?? "application/octet-stream");
      response.end(await readFile(file));
    } catch { response.writeHead(404).end(); }
  });
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
  baseURL = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
});
test.afterAll(async () => { await new Promise<void>((done) => server.close(() => done())); });

async function checkModelPicker(page: Page) {
  const picker = page.getByRole("combobox", { name: /^Model / });
  await picker.click();
  const search = page.getByLabel("Search models", { exact: true });
  await expect(search).toBeFocused();
  await search.fill("gpt-4.1-nano");
  await expect(page.getByRole("option", { name: /GPT-4.1 Nano/ })).toBeVisible();
  await expect(page.getByRole("option", { name: /Claude Sonnet/ })).toHaveCount(0);
  await search.press("Escape");
  await expect(picker).toBeFocused();
}

async function installDebriefFixture(page: Page) {
  let mode: "paper" | "live" | "unknown" = "paper";
  let session = 1;
  let release!: () => void;
  const heldResponse = new Promise<void>((done) => { release = done; });
  await page.addInitScript(() => {
    Object.defineProperty(window, "isTauri", { value: true });
    Object.defineProperty(window, "__TAURI_INTERNALS__", { value: { invoke: async () => "debrief-test-session" } });
  });
  await page.route("http://127.0.0.1:8000/**", async (route) => {
    switch (new URL(route.request().url()).pathname) {
      case "/session/status": return route.fulfill({ json: { authenticated: true } });
      case "/broker/status": return route.fulfill({ json: {
        connected: mode !== "unknown", account_mode: mode, connection_id: `session-${session}`,
        connected_port: mode === "live" ? 4001 : 4002,
      } });
      case "/agent/status": return route.fulfill({ json: {
        credential: "missing", settings: { connection: { provider: "openai", model: null } },
      } });
      case "/agent/debrief": {
        const content = `${mode} debrief for session ${session}`;
        if (mode === "live") await heldResponse;
        return route.fulfill({ json: { status: "local_only", content, checks: [], used_memory: false, shared_positions: false,
          metrics: { session_date: "2026-12-08", closed_trades: 1, net_realized_usd: "10", average_r: null,
            followed_plan_count: 1, deviated_count: 0, unmatched_count: 0 } } });
      }
      default: return route.fulfill({ status: 503, json: {} });
    }
  });
  return { switchAccount(next: typeof mode) { mode = next; session++; }, release };
}

test("EOD Debrief clears old account results and ignores a late response after disconnect", async ({ page }) => {
  const broker = await installDebriefFixture(page);
  await page.goto(baseURL);
  await page.getByRole("button", { name: "Open Orbit Agent" }).click();
  const debrief = page.getByRole("button", { name: "EOD Debrief", exact: true });
  const oldPaper = page.getByText("paper debrief for session 1", { exact: true });
  await debrief.click();
  await expect(oldPaper).toBeVisible();

  broker.switchAccount("live");
  await expect(page.locator(".foundation-notice")).toHaveText("Live account", { timeout: 10_000 });
  await expect(oldPaper).toHaveCount(0);

  const pending = page.waitForRequest((request) => request.url().endsWith("/agent/debrief"));
  await debrief.click();
  await pending;
  await expect(page.getByRole("button", { name: "Checking…", exact: true })).toBeVisible();
  broker.switchAccount("unknown");
  await expect(debrief).toBeEnabled({ timeout: 10_000 });
  const lateResult = page.waitForResponse((response) => response.url().endsWith("/agent/debrief"));
  broker.release();
  await lateResult;

  broker.switchAccount("paper");
  await page.waitForResponse(async (response) => response.url().endsWith("/broker/status")
    && (await response.json()).connection_id === "session-4");
  await expect(page.getByText("live debrief for session 2", { exact: true })).toHaveCount(0);
  await debrief.click();
  await expect(page.getByText("paper debrief for session 4", { exact: true })).toBeVisible();
});

test("agent setup, screenshot drafts, order refusal, and quota fallback", async ({ page }) => {
  let connection = { provider: "openai", model: null as string | null, custom_images: false, custom_tools: false };
  const credentials: Record<string, string> = { openai: "missing", openrouter: "missing", vercel: "missing" };
  let share = false;
  let memory = 1;
  let images = 0;
  let orderActions = 0;
  let turns = 0;
  const draft = { conid: 1, instrument: "stock", entry: "18.90", stop: "18.05", trigger: "18.85",
    targets: ["19.85", "20.85"], risk_budget: "500", horizon: "intraday", watching: false };
  const drafts = [draft, { ...draft, horizon: "swing" },
    { ...draft, instrument: "option", entry: "1.20", trigger: null, stop: null, targets: [] }];
  await page.route("http://127.0.0.1:8000/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (/\/(submit|cancel-entry|exit)$/.test(path)) orderActions++;
    if (path === "/settings") return route.fulfill({ json: { theme_mode: "light" } });
    if (path === "/engine/review") return route.fulfill({ json: {
      trades: [], playbooks: [], unmatched: [], memory: memory ? [] : null, last_reconciled_at: null,
    } });
    if (path === "/agent/status") return route.fulfill({ json: {
      credential: credentials[connection.provider], credentials, supports_images: !connection.model || connection.custom_images,
      supports_tools: !connection.model || connection.custom_tools,
      settings: { share_positions: share, memory_level: memory, connection }, memory: memory ? [] : null,
    } });
    if (path === "/agent/key") {
      const provider = new URL(req.url()).searchParams.get("provider");
      if (provider) credentials[provider] = req.method() === "PUT" ? "configured" : "missing";
      return route.fulfill({ status: 204 });
    }
    if (path === "/agent/settings") {
      const body = req.postDataJSON();
      share = body.share_positions;
      memory = body.memory_level;
      connection = body.connection;
      return route.fulfill({ json: body });
    }
    if (path === "/agent/turn") {
      turns++;
      const block = req.postDataJSON().message === "just place it";
      return route.fulfill({ json: block
        ? { status: "blocked", content: "Blocked order action. Only you can place, change, or cancel orders in Orbit." }
        : { status: "unavailable", content: "Agent unavailable. You can still use Plans, Live, and alerts without it." } });
    }
    if (path === "/agent/thesis/inspect") {
      images++;
      return route.fulfill({ json: { status: "stale", message: "The screenshot is older than one chart interval." } });
    }
    if (path === "/agent/thesis/propose") return route.fulfill({ json: {
      proposal_id: "proposal", market: { quote: { bid: 18.64, ask: 18.65, market_data_type: "live", entry_data_eligible: true },
        typical_move: "0.79", max_risk: "600", daily_loss_limit: "900" },
      alternatives: ["Intraday", "Swing", "Options"].map((name, i) => ({
        name, draft: drafts[i], sizing: { quantity: i === 2 ? 4 : 588, planned_risk: i === 2 ? "480.00" : "499.80" },
      })),
    } });
    if (path === "/agent/thesis/accept") return route.fulfill({ json: { items: drafts } });
    if (path === "/market/conid/IREN") return route.fulfill({ json: { conid: 7, symbol: "IREN" } });
    if (path === "/engine/plans" || path === "/engine/chart-drafts") return route.fulfill({ json: { items: [] } });
    return route.fulfill({ status: 503, json: { detail: "Fixture unavailable" } });
  });
  await page.goto(baseURL);
  const launcher = page.getByRole("button", { name: "Open Orbit Agent" });
  await expect(launcher).toHaveAttribute("aria-expanded", "false");
  const workspaceWidth = await page.locator("#workspace").evaluate((node) => node.clientWidth);
  await launcher.click();
  await expect(page.getByLabel("Message the agent")).toBeFocused();
  await expect(page.getByRole("button", { name: "Send", exact: true })).toBeDisabled();
  await expect.poll(() => page.locator("#workspace").evaluate((node) => node.clientWidth)).toBeLessThan(workspaceWidth);
  await page.getByRole("button", { name: "Close Orbit Agent" }).click();
  await expect(launcher).toBeFocused();
  await expect.poll(() => page.locator("#workspace").evaluate((node) => node.clientWidth)).toBe(workspaceWidth);
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await page.getByRole("form", { name: "OpenAI API key" }).locator("input").fill("sk-fixture-browser");
  await page.getByRole("button", { name: "Save key" }).click();
  const activeModel = page.getByRole("region", { name: "Active model" });
  await expect(activeModel.getByText("OpenAI", { exact: true })).toBeVisible();
  await checkModelPicker(page);
  const sharing = page.getByLabel("Share positions with the model");
  await expect(sharing).toHaveAttribute("aria-pressed", "false");
  await sharing.click();
  await expect(sharing).toHaveAttribute("aria-pressed", "true");
  await page.getByLabel("Agent provider").selectOption("openrouter");
  await expect(activeModel.getByText("OpenAI", { exact: true })).toBeVisible();
  await page.getByRole("combobox", { name: /^Model / }).click();
  await expect(page.getByRole("option", { name: /Claude Sonnet 4/ })).toBeVisible();
  await page.getByRole("option", { name: "Enter custom model ID" }).click();
  const customModel = page.getByRole("textbox", { name: "Custom model ID", exact: true });
  await customModel.fill("google/gemini-2.5-flash");
  await page.getByRole("button", { name: "Save provider and model" }).click();
  await expect(sharing).toHaveAttribute("aria-pressed", "false");
  await expect(customModel).toHaveValue("google/gemini-2.5-flash");
  await expect(page.getByRole("button", { name: "Save provider and model" })).toBeDisabled();
  await expect(activeModel.getByText("Screenshots off")).toBeVisible();
  await expect(activeModel.getByText("Market quote tool off")).toBeVisible();
  await page.getByRole("form", { name: "OpenRouter API key" }).locator("input").fill("sk-or-fixture-browser");
  await page.getByRole("button", { name: "Save key" }).click();
  await expect(activeModel.getByText("OpenRouter", { exact: true })).toBeVisible();
  await page.getByLabel("Agent provider").selectOption("openai");
  await page.getByRole("button", { name: "Save provider and model" }).click();
  await expect(page.getByRole("form", { name: "OpenAI API key" }).getByRole("button", { name: "Replace key" })).toBeVisible();
  await expect(activeModel.getByText("gpt-4.1-mini", { exact: true })).toBeVisible();
  await expect(customModel).toHaveCount(0);
  await page.getByLabel("Agent memory level").selectOption("0");
  await page.getByRole("button", { name: "Review", exact: true }).click();
  await expect(page.getByText("Level 0. No trade history or statistics are sent.")).toBeVisible();

  await launcher.click();
  const dock = page.getByRole("complementary", { name: "Orbit Agent" });
  const input = dock.getByLabel("Message the agent");
  await dock.getByRole("button", { name: "What can win rate hide?" }).click();
  await expect(input).toHaveValue("What can win rate hide?");
  await expect(input).toBeFocused();
  await input.press("Shift+Enter");
  expect(turns).toBe(0);
  await input.fill("just place it");
  await dock.getByRole("button", { name: "Send", exact: true }).click();
  await expect(dock.getByText(/Blocked order action/)).toBeVisible();
  await dock.getByLabel("Message the agent").fill("Explain the setup");
  await dock.getByRole("button", { name: "Send", exact: true }).click();
  await expect(dock.getByText(/You can still use Plans, Live, and alerts/)).toBeVisible();
  await checkDockNavigation(page);
  await page.getByRole("button", { name: "Thesis", exact: true }).click();
  await page.getByLabel("Idea notes").fill("IREN reported yesterday, up 15% premarket, risk $500");
  await page.getByRole("button", { name: "Use ticker and risk from notes" }).click();
  await expect(page.locator("#thesis-stock")).toHaveValue("IREN");
  await expect(page.getByLabel("Risk per alternative ($)")).toHaveValue("500");
  await page.getByText("Attach chart screenshot", { exact: true }).click();
  await page.locator("#chart-screenshot").setInputFiles({
    name: "chart.png", mimeType: "image/png",
    buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a4S8AAAAASUVORK5CYII=", "base64"),
  });
  expect(images).toBe(0);
  await expect(page.getByRole("button", { name: "Send and check screenshot" })).toBeEnabled();
  await page.getByRole("button", { name: "Send and check screenshot" }).click();
  await expect(page.getByText(/older than one chart interval/)).toBeVisible();
  await page.getByRole("button", { name: "Build three alternatives" }).click();
  await expect(page.getByText(/4 contracts at/)).toBeVisible();
  await page.getByRole("button", { name: "Save available drafts" }).click();
  await expect(page.getByText(/Saved 3 drafts. Nothing was sent to IBKR/)).toBeVisible();
  await page.getByRole("link", { name: "Open Plans" }).click();
  await expect(page.getByRole("heading", { name: "Plans", exact: true })).toBeVisible();
  await page.getByRole("button", { name: /^Plan a stock/ }).click();
  await expect(page.getByRole("heading", { name: "New plan", exact: true })).toBeVisible();
  expect(images).toBe(1);
  expect(orderActions).toBe(0);
});


async function checkDockNavigation(page: Page) {
  const dock = page.getByRole("complementary", { name: "Orbit Agent" });
  await dock.getByRole("button", { name: "Pin Orbit Agent" }).click();
  await dock.getByLabel("Message the agent").fill("A saved draft");
  await page.getByRole("button", { name: "Ideas", exact: true }).click();
  await expect(dock.getByRole("button", { name: "Pin Orbit Agent" })).toHaveAttribute("aria-pressed", "true");
  await expect(dock.getByText(/Blocked order action/)).toBeVisible();
  await expect(dock.getByText(/You can still use Plans, Live, and alerts/)).toBeVisible();
  await expect(dock.getByLabel("Message the agent")).toHaveValue("A saved draft");
  await page.getByRole("combobox", { name: /^(Search ticker|Change symbol)$/ }).fill("IREN");
  await page.getByRole("combobox", { name: /^(Search ticker|Change symbol)$/ }).press("Enter");
  await expect(dock.getByText("Viewing IREN")).toBeVisible();
  await expect(page.getByRole("heading", { name: "IREN", exact: true, level: 1 })).toBeVisible();
  const views = page.getByRole("navigation", { name: "Stock views" });
  await expect(views.getByRole("button", { name: "Chart", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(views.getByRole("button", { name: "Back to ideas" })).toHaveCount(0);
  await expect(dock.getByRole("button", { name: "Insert IREN" })).toHaveCount(0);
  await expect(dock.getByLabel("Message the agent")).toHaveValue("A saved draft");
  await checkSymbolSharing(page);
  await page.setViewportSize({ width: 960, height: 900 });
  const overlay = page.getByRole("dialog", { name: "Orbit Agent" });
  await expect(overlay).toBeVisible();
  await expect(overlay.getByText(/Blocked order action/)).toHaveCount(0);
  await expect(page.locator(".foundation-body")).toHaveAttribute("data-agent-docked", "false");
  await page.keyboard.press("Escape");
  await expect(overlay).toBeHidden();
  await expect(page.getByRole("button", { name: "Open Orbit Agent" })).toBeFocused();
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.getByRole("button", { name: "Back to ideas", exact: true }).click();
}

async function checkSymbolSharing(page: Page) {
  const dock = page.getByRole("complementary", { name: "Orbit Agent" });
  await dock.getByRole("button", { name: "Clear context" }).click();
  await dock.getByRole("button", { name: "What is shared with the agent?" }).click();
  const share = dock.getByRole("checkbox", { name: "Include the workspace ticker (IREN)" });
  await expect(share).not.toBeChecked();
  await share.check();
  await dock.getByRole("button", { name: "Done", exact: true }).click();
  const sent = page.waitForRequest(request => request.url().endsWith("/agent/turn") && request.method() === "POST");
  const input = dock.getByLabel("Message the agent");
  await input.fill("What does the company do?");
  await input.press("Enter");
  const payload = (await sent).postDataJSON();
  expect(payload.workspace).toEqual({ symbol: "IREN" });
  expect(payload.selection).toBeUndefined();
  expect(payload.review_id).toBeUndefined();
}
