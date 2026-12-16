import { expect, type Page, type Route } from "@playwright/test";

type ServeMarket = (route: Route, url: URL, now: string, revision: string, refs: boolean) => Promise<void>;

function fixture(page: Page) {
  const stamp = "2026-12-14T15:00:00Z";
  const draft = { conid: 101, instrument: "stock", entry: "100", trigger: "98", stop: "95",
    targets: ["105"], risk_budget: "50", horizon: "swing", watching: false };
  const plans = [
    { id: "root-plan", revision: 2, draft, created_at: stamp },
    { id: "child-plan", revision: 4, draft: { ...draft, risk_budget: "75" }, created_at: stamp },
  ];
  const tree = {
    id: "scenario-one", root_plan_id: "root-plan", name: "Two paths", underlying_conid: 101,
    underlying_symbol: "ALFA", created_at: stamp, updated_at: stamp,
    nodes: [
      { id: "root", plan_id: "root-plan", parent_node_id: null, label: "Primary", branch_kind: "primary" },
      { id: "child", plan_id: "child-plan", parent_node_id: "root", label: "Retest",
        branch_kind: "conditional", trigger_condition: "below", trigger_price: "96" },
    ],
  };
  const requests: { path: string; body: Record<string, unknown> }[] = [];
  const state = { theme: "dark", reviewDeadline: null as string | null, providerUnavailable: false };
  const count = (path: string) => requests.filter(item => item.path === path).length;
  const lastSelection = () => requests.filter(item => item.path === "/agent/critique").slice(-1)[0]?.body.selection;
  const dock = page.getByRole("region", { name: "Context review" });
  return { stamp, plans, tree, requests, state, count, lastSelection, dock };
}

type Context = ReturnType<typeof fixture>;

async function serveReview(route: Route, ctx: Context, now: string) {
  const request = route.request();
  const { reviewDeadline } = ctx.state;
  const { selection } = request.postDataJSON();
  const findings = {
    setup: { code: "setup_coverage", title: "Completed-session setup", detail: "Playbook rules verified." },
    chart: { code: "chart_coverage", title: "Saved chart evidence", detail: "Daily interval verified." },
    plan: { code: "planned_risk", title: "Planned risk", detail: "Local risk calculation.", field: "risk_budget" },
    scenario: { code: "scenario_branch", title: "Conditional path", detail: "Retest matches at 96.", node_id: "child", field: "trigger" },
  };
  const kind = selection.kind as keyof typeof findings;
  const stale = reviewDeadline !== null && Date.now() >= Date.parse(reviewDeadline);
  return route.fulfill({ json: {
    status: "local_only", target_label: "ALFA", content: "", checks: [], shared_positions: false, used_memory: false,
    review: { status: stale ? "insufficient" : "ready", label: "ALFA",
      valid_until: stale ? null : reviewDeadline, observed_at: now, review_id: stale ? null : "a".repeat(64),
      findings: stale ? [] : [{ ...findings[kind], evidence: ["Fixture source"], recheck: "Refresh the local evidence.", severity: "info" }] },
  } });
}

async function install(page: Page, ctx: Context, serveMarket: ServeMarket) {
  const { plans, tree, requests, state } = ctx;
  await page.route("http://127.0.0.1:8000/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    if (request.method() !== "GET" && request.method() !== "OPTIONS") {
      requests.push({ path, body: request.postData() ? request.postDataJSON() : {} });
    }
    const now = new Date().toISOString();
    if (path === "/health") return route.fulfill({ json: { status: "ok" } });
    if (path === "/session/status") return route.fulfill({ json: { authenticated: true } });
    if (path === "/settings") return route.fulfill({ json: { theme_mode: state.theme } });
    if (path === "/agent/status") return route.fulfill({ json: {
      settings: { share_positions: false, memory_level: 0,
        connection: { provider: "openai", model: null, custom_images: false, custom_tools: false } },
      credentials: { openai: "configured", openrouter: "missing", vercel: "missing" },
      credential: "configured", supports_images: false, supports_tools: false,
      readiness: { effective_model: "gpt-5.4-mini", state: "available" },
    } });
    if (path === "/engine/plans") return route.fulfill({ json: { items: plans } });
    if (path === "/engine/chart-drafts") return route.fulfill({ json: { items: [] } });
    if (path === "/engine/scenarios") return route.fulfill({ json: { items: [tree] } });
    if (path === "/engine/size") return route.fulfill({ json: { symbol: "ALFA", sizing: { quantity: 10, planned_risk: "50" } } });
    if (path === "/agent/critique") return serveReview(route, ctx, now);
    if (path === "/agent/turn") return route.fulfill({ json: state.providerUnavailable
      ? { status: "unavailable", content: "Provider unavailable for this review." }
      : { status: "answered", content: "Simulated explanation for the current review." } });
    return serveMarket(route, url, now, "rev-1", true);
  });
}

async function checkSetup(page: Page, ctx: Context, baseURL: string) {
  const { count, lastSelection, dock, requests } = ctx;
  await page.goto(`${baseURL}/ideas`);
  await expect(page.locator(".plan-agent-shell")).toHaveAttribute("data-theme", "dark");
  await page.getByRole("button", { name: "Why this setup?" }).click();
  const chart = page.locator(".discovery-chart-svg");
  await expect(chart).toBeVisible();
  await chart.evaluate((node) => { node.setAttribute("data-review-test", "original"); });
  expect(count("/agent/critique")).toBe(0);
  await page.getByRole("button", { name: "Review setup", exact: true }).click();
  await expect(dock.getByText("Completed-session setup", { exact: true })).toBeVisible();
  expect(lastSelection()).toMatchObject({ kind: "setup", timeframe: "1d" });
  expect(count("/agent/turn")).toBe(0);

  await dock.getByRole("button", { name: "Request provider explanation" }).click();
  await expect(page.getByText("Simulated explanation for the current review.")).toBeVisible();
  expect(count("/agent/turn")).toBe(1);
  expect(requests.find(item => item.path === "/agent/turn")?.body).toMatchObject({
    selection: { kind: "setup" }, review_id: "a".repeat(64),
  });
  await expect(chart).toHaveAttribute("data-review-test", "original");

  await page.getByRole("button", { name: "Open chart", exact: true }).click();
  const timeframe = page.getByLabel("Chart timeframe");
  await expect(timeframe).toBeVisible();
  await timeframe.evaluate((node) => { node.setAttribute("data-review-test", "chart"); });
  await page.getByRole("button", { name: "Review chart", exact: true }).click();
  await expect(dock.getByText("Saved chart evidence", { exact: true })).toBeVisible();
  expect(lastSelection()).toMatchObject({ kind: "chart" });
  expect(count("/agent/turn")).toBe(1);
  await expect(timeframe).toHaveAttribute("data-review-test", "chart");
  const question = "Which daily chart rule matters?";
  await page.getByRole("textbox", { name: "Message the agent" }).fill(question);
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect.poll(() => count("/agent/turn")).toBe(2);
  expect(requests.filter(item => item.path === "/agent/turn")[1]?.body).toMatchObject({
    message: question, selection: { kind: "chart" }, review_id: "a".repeat(64),
  });
}

async function checkPlans(page: Page, ctx: Context, baseURL: string) {
  const { count, lastSelection, dock, state } = ctx;
  state.theme = "light";
  await page.goto(`${baseURL}/plans`);
  await expect(page.locator(".plan-agent-shell")).toHaveAttribute("data-theme", "light");
  const root = page.getByRole("region", { name: "Draft plans" }).getByRole("article").first();
  await root.getByRole("button", { name: "Devil's Advocate" }).click();
  await expect(dock.getByText("Planned risk", { exact: true })).toBeVisible();
  expect(lastSelection()).toMatchObject({ kind: "plan", plan_id: "root-plan", revision: 2 });
  expect(count("/agent/turn")).toBe(2);
  await dock.getByRole("button", { name: "View evidence for Planned risk" }).click();
  await expect(root.getByText("Budget $50", { exact: true })).toBeFocused();

  state.providerUnavailable = true;
  await dock.getByRole("button", { name: "Request provider explanation" }).click();
  await expect(dock.getByText("Provider explanation unavailable.")).toBeVisible();
  await expect(dock.getByText("Planned risk", { exact: true })).toBeVisible();
  expect(count("/agent/turn")).toBe(3);

  await root.getByRole("button", { name: "Edit plan" }).click();
  const draftEditor = page.getByRole("form", { name: "Draft a stock plan" });
  const stop = draftEditor.getByLabel("Protective stop ($)", { exact: true });
  await stop.fill("101");
  await draftEditor.getByRole("button", { name: "Review draft" }).click();
  await expect(dock.getByText(/local-only draft feedback/)).toBeVisible();
  await expect(dock.getByText("Protective stop needs review", { exact: true })).toBeVisible();
  await dock.getByRole("button", { name: "View evidence for Protective stop needs review" }).click();
  await expect(stop).toBeFocused();
  expect(count("/agent/critique")).toBe(3);
  expect(count("/agent/turn")).toBe(3);
  await draftEditor.getByRole("button", { name: "Close", exact: true }).click();
  await page.getByRole("button", { name: "Close Orbit Agent" }).click();
}

async function checkScenario(page: Page, ctx: Context) {
  const { count, lastSelection, dock, requests, state, stamp } = ctx;
  await page.setViewportSize({ width: 390, height: 844 });
  state.reviewDeadline = new Date(Date.now() + 5_000).toISOString();
  await page.locator('summary[aria-label="Scenario actions"]').click();
  await page.getByRole("region", { name: "Scenario trees" }).getByRole("button", { name: "Devil's Advocate" }).click();
  await expect(dock.getByText("Conditional path", { exact: true })).toBeVisible();
  expect(lastSelection()).toMatchObject({
    kind: "scenario", scenario_tree_id: "scenario-one", revisions: { "root-plan": 2, "child-plan": 4 }, updated_at: stamp,
  });
  expect(count("/agent/turn")).toBe(3);
  await expect(dock.getByRole("button", { name: "Request provider explanation" })).toHaveCount(0, { timeout: 10_000 });
  const size = await page.evaluate(() => ({ width: innerWidth, content: document.documentElement.scrollWidth }));
  expect(size.content).toBeLessThanOrEqual(size.width);
  await expect(dock.getByText("Available evidence is insufficient for a provider explanation.")).toBeVisible();
  expect(count("/agent/critique")).toBe(5);
  expect(requests.filter(item => !["/agent/critique", "/agent/turn", "/engine/size", "/engine/chart-drafts/size", "/rs/leaders/refresh", "/scanner/board", "/scanner/evidence"].includes(item.path))).toEqual([]);
}

export async function verifyAgentReview(page: Page, baseURL: string, serveMarket: ServeMarket) {
  const ctx = fixture(page);
  await install(page, ctx, serveMarket);
  await checkSetup(page, ctx, baseURL);
  await checkPlans(page, ctx, baseURL);
  await checkScenario(page, ctx);
}
