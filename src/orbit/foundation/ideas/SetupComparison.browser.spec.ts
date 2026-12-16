import { verifyAgentReview } from "./agentReviewWalkthrough";
import { test, expect, type Page, type Route } from "@playwright/test";
import { createServer, type Server } from "node:http";
import { mkdir, readFile } from "node:fs/promises";
import { extname, resolve } from "node:path";
import type { AddressInfo } from "node:net";

let server: Server;
let baseURL: string;
const secret = "phase1-comparison-fixture";
const evidenceDir = "/private/tmp/orbit-phase1-evidence";

const BARS = Array.from({ length: 22 }, (_, i) => {
  const base = 96 + i * 0.35;
  return {
    session: `2026-11-${String(i + 1).padStart(2, "0")}`,
    open: Number((base - 0.2).toFixed(2)),
    high: Number((base + 0.9).toFixed(2)),
    low: Number((base - 0.6).toFixed(2)),
    close: Number((base + 0.4).toFixed(2)),
    volume: 120_000 + i * 5_000,
  };
});

function makeEvidenceItem(conid: number, symbol: string, sectorEtf: string, rs: number, close: number, ref: number) {
  return {
    conid,
    symbol,
    sector_etf: sectorEtf,
    sector_source: "ibkr",
    rs_percentile: rs,
    analysis: {
      conid,
      source: "tws",
      coverage: { daily: 120, weekly: 52, rs: "top_30_only", ath: "verified" },
      indicators: {},
      playbooks: [
        {
          id: "bor",
          match: true,
          rules: [
            { rule: "daily_close_holds_level", value: close, required: ref, pass: true, coverage: "known" },
            { rule: "break_volume_ratio", value: 1.8, required: 1.5, pass: true, coverage: "known" },
          ],
        },
      ],
    },
    daily_as_of: "2026-12-12",
    intraday_as_of: null,
    valid_until: "2099-12-13T16:00:00Z",
    avg_dollar_volume_20d: 25_000_000,
    range_pct: 2.2,
    session_dollar_volume: 18_000_000,
    filter_state: "verified",
    filter_reasons: [],
    chart: BARS,
    quality: "complete",
    missing: [],
  };
}

async function installTauriAndWsMock(page: Page) {
  await page.addInitScript(({ token }) => {
    Object.defineProperty(window, "isTauri", { value: true });
    Object.defineProperty(window, "__TAURI_INTERNALS__", {
      value: {
        invoke: async (command: string) => {
          if (command === "sidecar_session") return token;
          throw new Error(`Unsupported command: ${command}`);
        },
      },
    });
    const NativeWS = window.WebSocket;
    class MockWS {
      static CONNECTING = 0;
      static OPEN = 1;
      static CLOSING = 2;
      static CLOSED = 3;
      readyState = 0;
      onopen?: () => void;
      onmessage?: (e: { data: string }) => void;
      onclose?: () => void;
      onerror?: () => void;
      constructor(url: string, protocols?: string | string[]) {
        if (!url.includes("/broker/ws")) return new NativeWS(url, protocols) as unknown as MockWS;
        queueMicrotask(() => {
          this.readyState = 1;
          this.onopen?.();
        });
      }
      send() {}
      close() { this.readyState = 3; }
    }
    window.WebSocket = MockWS as unknown as typeof WebSocket;
  }, { token: secret });
}

test.beforeAll(async () => {
  await mkdir(evidenceDir, { recursive: true });
  const root = resolve("dist");
  const types: Record<string, string> = {
    ".js": "text/javascript",
    ".css": "text/css",
    ".html": "text/html",
    ".woff2": "font/woff2",
    ".svg": "image/svg+xml",
  };
  server = createServer(async (request, response) => {
    const file = resolve(root, `.${decodeURIComponent(new URL(request.url ?? "/", "http://localhost").pathname)}`);
    if (!file.startsWith(`${root}/`)) {
      response.writeHead(403).end();
      return;
    }
    try {
      const asset = extname(file) ? file : resolve(root, "index.html");
      response.setHeader("Content-Type", types[extname(asset)] ?? "application/octet-stream");
      response.end(await readFile(asset));
    } catch {
      response.writeHead(404).end();
    }
  });
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
  baseURL = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
});

test.afterAll(async () => {
  if (server) await new Promise<void>((done) => server.close(() => done()));
});

function serveMarket(route: Route, url: URL, nowIso: string, rulesRevision: string, withRefs: boolean) {
  const syms = ["ALFA", "BRVO", "CHRL"];
  switch (url.pathname) {
    case "/broker/status": return serveBrokerStatus(route);
    case "/market/assessment": return serveMarketAssessment(route, nowIso);
    case "/engine/playbooks": return servePlaybooks(route);
    case "/engine/candidates": return serveCandidates(route, syms, nowIso);
    case "/sectors/rotation-strip": return serveSectors(route, withRefs);
    case "/scanner/board": return serveBoard(route, syms, nowIso);
    case "/scanner/evidence": return serveEvidence(route, syms, nowIso, rulesRevision, withRefs);
    case "/scanner/prices": return servePrices(route, url, nowIso);
    case "/scanner/presets": return servePresets(route);
    default: return route.fulfill({ status: 404, json: { detail: "not mocked" } });
  }
}

async function serveBrokerStatus(route: Route) {
  return route.fulfill({
    status: 200,
    json: {
      connected: true,
      connection_id: "fixture-conn",
      adapter_state: "connected",
      connected_port: 4002,
      api_server_available: true,
      kill_switch_active: false,
      reconciliation_summary: { position_count: 0, open_order_count: 0, unmanaged_order_count: 0 },
    },
  });
}

async function serveMarketAssessment(route: Route, nowIso: string) {
  return route.fulfill({
    status: 200,
    json: {
      status: "complete",
      posture: "healthy",
      expected_session: "2026-12-12",
      evidence_session: "2026-12-12",
      calculated_at: nowIso,
      indices: [
        { symbol: "SPY", close: 600, trend: "constructive" },
        { symbol: "QQQ", close: 520, trend: "constructive" },
        { symbol: "IWM", close: 230, trend: "constructive" },
      ],
      sectors: [],
      participation: { total: 11, available: 11, missing: 0, confirmed_above: 8, possible_above_min: 8, possible_above_max: 8 },
      issues: [],
    },
  });
}

async function servePlaybooks(route: Route) {
  return route.fulfill({
    status: 200,
    json: {
      lpb: { postures: ["healthy"] },
      bo: { postures: ["healthy"] },
      bor: { postures: ["healthy"] },
      ath: { postures: ["healthy"] },
      orb: { postures: ["healthy"] },
    },
  });
}

async function serveCandidates(route: Route, syms: string[], nowIso: string) {
  return route.fulfill({
    status: 200,
    json: {
      items: [
        { conid: 101, symbol: syms[0], name: "Alfa Corp", lists: ["focus"], leader: true },
        { conid: 102, symbol: syms[1], name: "Bravo Energy", lists: ["focus"], leader: true },
        { conid: 103, symbol: syms[2], name: "Charlie Ind", lists: [], leader: true },
      ],
      watchlists: [{ id: "focus", name: "Focus" }],
      rs: {
        status: "available",
        source_revision: "rs-1",
        source_published_at: nowIso,
        fetched_at: nowIso,
        evidence_session: "2026-12-12",
        items: [
          { conid: 101, symbol: syms[0], company_name: "Alfa Corp", sector: "Technology", raw_strength: 1.3, source_price: 102.4, avg_volume_50: 2e7, source_rank: 2, published_percentile: 91 },
          { conid: 102, symbol: syms[1], company_name: "Bravo Energy", sector: "Energy", raw_strength: 1.5, source_price: 68.25, avg_volume_50: 1.5e7, source_rank: 1, published_percentile: 97 },
          { conid: 103, symbol: syms[2], company_name: "Charlie Ind", sector: "Industrials", raw_strength: 1.2, source_price: 81.5, avg_volume_50: 1.2e7, source_rank: 3, published_percentile: 88 },
        ],
      },
    },
  });
}

async function serveSectors(route: Route, withRefs: boolean) {
  const sref = withRefs ? "sr_11111111111111111111111111" : undefined;
  return route.fulfill({
    status: 200,
    json: [
      { symbol: "XLK", name: "Technology", conid: 1, rs_1w: 3.2, rs_1m: 4.1, rs_3m: 6.2, rs_intraday: 0.4, ret_1w: 4.0, ret_1m: 5.0, ret_3m: 7.0, ret_intraday: 0.5, coverage: "available", session_date: "2026-12-12", sector_ref: sref },
      { symbol: "XLE", name: "Energy", conid: 2, rs_1w: 1.4, rs_1m: 2.0, rs_3m: 3.1, rs_intraday: 0.2, ret_1w: 2.0, ret_1m: 2.5, ret_3m: 4.0, ret_intraday: 0.2, coverage: "available", session_date: "2026-12-12", sector_ref: sref },
      { symbol: "XLI", name: "Industrials", conid: 3, rs_1w: 0.6, rs_1m: 1.1, rs_3m: 2.0, rs_intraday: 0.1, ret_1w: 1.0, ret_1m: 1.5, ret_3m: 2.5, ret_intraday: 0.1, coverage: "available", session_date: "2026-12-12", sector_ref: sref },
    ],
  });
}

async function serveBoard(route: Route, syms: string[], nowIso: string) {
  return route.fulfill({
    status: 200,
    json: {
      connection_id: "fixture-conn",
      snapshot_id: "snap-1",
      preset_id: "top_gainers",
      source_as_of: nowIso,
      served_at: nowIso,
      cached: false,
      state: "fresh",
      note: null,
      rows: [
        { conid: 101, symbol: syms[0], company_name: "Alfa Corp", provider_rank: 1, scan_value: "+2.1%" },
        { conid: 102, symbol: syms[1], company_name: "Bravo Energy", provider_rank: 2, scan_value: "+0.8%" },
        { conid: 103, symbol: syms[2], company_name: "Charlie Ind", provider_rank: 3, scan_value: "+1.3%" },
      ],
    },
  });
}

async function serveEvidence(route: Route, syms: string[], nowIso: string, rulesRevision: string, withRefs: boolean) {
  const body = route.request().postDataJSON() as { conids: number[]; connection_id: string; snapshot_id?: string | null };
  const all: Record<number, ReturnType<typeof makeEvidenceItem> & { evidence_ref?: string }> = {
    101: { ...makeEvidenceItem(101, syms[0], "XLK", 91, 102.4, 100), evidence_ref: withRefs ? "ev_aaaaaaaaaaaaaaaaaaaaaaaaaa" : undefined },
    102: { ...makeEvidenceItem(102, syms[1], "XLE", 97, 68.25, 68), evidence_ref: withRefs ? "ev_bbbbbbbbbbbbbbbbbbbbbbbbbb" : undefined },
    103: { ...makeEvidenceItem(103, syms[2], "XLI", 88, 81.5, 80), evidence_ref: withRefs ? "ev_cccccccccccccccccccccccccc" : undefined },
  };
  return route.fulfill({
    status: 200,
    json: {
      connection_id: body.connection_id,
      snapshot_id: body.snapshot_id ?? null,
      checked_at: nowIso,
      session_date: "2026-12-12",
      posture: "healthy",
      rules_revision: rulesRevision,
      leader_revision: "rs-1",
      items: body.conids.map((id) => all[id]).filter(Boolean),
      errors: [],
    },
  });
}

async function servePrices(route: Route, url: URL, nowIso: string) {
  const ids = (url.searchParams.get("conids") ?? "").split(",").map(Number).filter(Boolean);
  const quotes: Record<number, number> = { 101: 102.4, 102: 68.25, 103: 81.5 };
  const validUntil = new Date(Date.now() + 5_000).toISOString();
  return route.fulfill({
    status: 200,
    json: {
      connection_id: "fixture-conn",
      served_at: nowIso,
      items: ids.map((id) => ({
        conid: id,
        last: quotes[id] ?? 100,
        prior_close: (quotes[id] ?? 100) - 1,
        high: (quotes[id] ?? 100) + 1,
        low: (quotes[id] ?? 100) - 2,
        volume: 1_000_000,
        received_at: nowIso,
        valid_until: validUntil,
        market_data_type: "live",
        state: "live",
      })),
    },
  });
}

async function servePresets(route: Route) {
  return route.fulfill({
    status: 200,
    json: [{ id: "top_gainers", label: "Top Gainers", description: "Top gainers", scan_code: "TOP_PERC_GAIN", location_code: "STK.US.MAJOR", instrument: "STK" }],
  });
}

test("verifies embedded, expanded, changed, limited views, themes, widths, a11y, zero extra requests, and p95 latency", async ({ page }) => {
  const pageErrors: string[] = [];
  const requestCounts = new Map<string, number>();
  let rulesRevision = "rev-1";

  page.on("pageerror", (err) => pageErrors.push(err.stack ?? err.message));
  await installTauriAndWsMock(page);

  await page.route("http://127.0.0.1:8000/**", async (route) => {
    const url = new URL(route.request().url());
    const key = `${route.request().method()} ${url.pathname}`;
    requestCounts.set(key, (requestCounts.get(key) ?? 0) + 1);
    const nowIso = new Date().toISOString();

    if (url.pathname === "/health") return route.fulfill({ status: 200, json: { status: "ok" } });
    if (url.pathname === "/session/status") return route.fulfill({ status: 200, json: { authenticated: true } });
    if (url.pathname === "/settings") {
      return route.fulfill({ status: 200, json: { theme_mode: "dark" } });
    }
    return serveMarket(route, url, nowIso, rulesRevision, false);
  });

  await page.goto(`${baseURL}/ideas`, { waitUntil: "networkidle" });
  await expect(page.getByRole("button", { name: "Compare 3" })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/ALFA leads this compared set on 5D sector strength/i)).toBeVisible();
  await expect(page.getByText(/BRVO has higher published RS \(97 vs 91\)/i)).toBeVisible();
  await page.locator(".discovery-split").scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${evidenceDir}/embedded-dark.png`, fullPage: false });

  // Mark SVG DOM node to assert zero chart remounts
  await page.evaluate(() => {
    const svg = document.querySelector(".discovery-chart-svg") as (SVGElement & { __orbitMarker?: boolean }) | null;
    if (svg) svg.__orbitMarker = true;
  });

  // Measure 30 warm expand/close interactions and verify zero incremental requests
  const snapshotBefore = new Map(requestCounts);
  const expandLatencies: number[] = [];
  for (let i = 0; i < 30; i += 1) {
    const t0 = performance.now();
    await page.getByRole("button", { name: "Compare 3" }).click();
    await page.getByRole("table", { name: "Setup comparison table" }).waitFor({ state: "visible" });
    expandLatencies.push(performance.now() - t0);
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "Compare 3" }).waitFor({ state: "visible" });
  }
  expandLatencies.sort((a, b) => a - b);
  const p50 = expandLatencies[Math.floor(expandLatencies.length * 0.5)];
  const p95 = expandLatencies[Math.floor(expandLatencies.length * 0.95)];
  console.log(`PHASE1_METRICS p50_ms=${p50.toFixed(2)} p95_ms=${p95.toFixed(2)} samples=${expandLatencies.length}`);
  expect(p95).toBeLessThan(150);

  // Verify zero chart remounts across 30 expand/close cycles
  const chartPreserved = await page.evaluate(() => {
    const svg = document.querySelector(".discovery-chart-svg") as (SVGElement & { __orbitMarker?: boolean }) | null;
    return svg?.__orbitMarker === true;
  });
  expect(chartPreserved).toBe(true);

  // Verify zero incremental agent, provider, order, draft, or history requests
  for (const [key, count] of requestCounts) {
    if (/agent|order|draft|chart|compare/i.test(key)) {
      expect(count - (snapshotBefore.get(key) ?? 0)).toBe(0);
    }
  }

  // Open expanded view and capture dark & light screenshots after 180ms appear transition completes
  await page.getByRole("button", { name: "Compare 3" }).click();
  await expect(page.getByRole("table", { name: "Setup comparison table" })).toBeVisible();
  await expect(page.getByText("Why first?")).toBeVisible();
  await expect(page.getByRole("button", { name: /Challenge comparison/i })).toHaveCount(0);
  const motion = await page.locator(".setup-comparison-pane").evaluate(async pane => {
    const animations = pane.getAnimations();
    const duration = Math.max(0, ...animations.map(a => Number(a.effect?.getTiming().duration)));
    await Promise.all(animations.map(a => a.finished));
    return duration;
  });
  console.log(`PHASE1_METRICS transition_ms=${motion}`);
  await page.locator(".discovery-split").scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${evidenceDir}/expanded-dark.png`, fullPage: false });

  // Switch to light theme via foundation [data-theme] attribute
  await page.evaluate(() => {
    document.documentElement.classList.remove("dark");
    document.documentElement.classList.add("light");
    document.querySelectorAll("[data-theme]").forEach((el) => el.setAttribute("data-theme", "light"));
  });
  await page.screenshot({ path: `${evidenceDir}/expanded-light.png`, fullPage: false });

  // Switch back to dark and test responsive widths (390, 1024, 1280, 1440) with no horizontal overflow
  await page.evaluate(() => {
    document.documentElement.classList.remove("light");
    document.documentElement.classList.add("dark");
    document.querySelectorAll("[data-theme]").forEach((el) => el.setAttribute("data-theme", "dark"));
  });
  for (const width of [390, 1024, 1280, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    expect(overflow, `Horizontal overflow at ${width}px`).toBe(false);
    if (width === 390) {
      await page.locator(".setup-comparison-pane").scrollIntoViewIfNeeded();
      await page.screenshot({ path: `${evidenceDir}/expanded-390.png`, fullPage: false });
    }
  }
  await page.setViewportSize({ width: 1440, height: 1000 });

  // Close, select BRVO (non-leading), expand and verify Selected vs Ranked #1
  await page.keyboard.press("Escape");
  await page.getByRole("option", { name: /BRVO/i }).click();
  await expect(page.getByText(/ALFA ranks ahead of selected BRVO/i)).toBeVisible();
  await page.getByRole("button", { name: "Compare 3" }).click();
  await expect(page.getByText("Ranked #1")).toBeVisible();
  await expect(page.getByText("Selected", { exact: true })).toBeVisible();

  // Trigger Evidence changed by rotating rules_revision and waiting for next evidence cycle
  await page.keyboard.press("Escape");
  await page.getByRole("option", { name: /ALFA/i }).click();
  await page.getByRole("button", { name: "Compare 3" }).click();
  rulesRevision = "rev-2";
  await expect(page.getByRole("heading", { name: "Evidence changed" })).toBeVisible({ timeout: 25_000 });
  await expect(page.getByText("Why first?")).toHaveCount(0);
  await expect(page.getByText(/Previous scan/)).toBeVisible();
  await expect(page.getByRole("table", { name: "Setup comparison table" }).getByText(/%$/)).toHaveCount(0);
  await page.screenshot({ path: `${evidenceDir}/changed-dark.png`, fullPage: false });

  // Refresh comparison recomputes locally with zero extra requests
  const beforeRefresh = new Map(requestCounts);
  await page.getByRole("button", { name: "Refresh comparison" }).click();
  await expect(page.getByText("Why first?")).toBeVisible();
  expect(requestCounts.get("POST /scanner/evidence") ?? 0).toBe(beforeRefresh.get("POST /scanner/evidence") ?? 0);

  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: /XLK/i }).click();
  await expect(page.getByRole("button", { name: /Compare \d/ })).toHaveCount(0);
  await expect(page.getByText(/no comparable peers here/i)).toBeVisible();
  await page.screenshot({ path: `${evidenceDir}/limited-dark.png`, fullPage: false });

  // Reduced motion check
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.getByRole("button", { name: /XLK/i }).click();
  await page.getByRole("button", { name: "Compare 3" }).click();
  await expect(page.getByRole("table", { name: "Setup comparison table" })).toBeVisible();

  await expect(page.locator(".setup-comparison-pane")).toHaveCSS("animation-name", "none");
  expect(pageErrors).toEqual([]);
});

async function checkChallengeContrast(page: Page) {
  const readings = await page.locator("td[data-challenge], .setup-challenge-lead").evaluateAll((nodes) => {
    const ctx = document.createElement("canvas").getContext("2d")!;
    const luminance = (color: string) => {
      ctx.fillStyle = color;
      ctx.fillRect(0, 0, 1, 1);
      const [r, g, b] = Array.from(ctx.getImageData(0, 0, 1, 1).data, (channel) => {
        const v = channel / 255;
        return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
      });
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    return nodes.map((node) => {
      const surface = node.closest(".setup-challenge-card") ?? node;
      const fg = luminance(getComputedStyle(node).color);
      const bg = luminance(getComputedStyle(surface).backgroundColor);
      return { text: node.textContent, ratio: (Math.max(fg, bg) + 0.05) / (Math.min(fg, bg) + 0.05) };
    });
  });
  expect(readings).toHaveLength(3);
  for (const { text, ratio } of readings) expect(ratio, text ?? "").toBeGreaterThanOrEqual(4.5);
}

test("Phase 2C opt-in synthetic challenge flow: schema, highlights, states, themes, widths, reduced motion, chart continuity, and 30 warm timings", async ({ page }) => {
  const pageErrors: string[] = [];
  const requestCounts = new Map<string, number>();
  const capturedBodies: unknown[] = [];
  let rulesRevision = "rev-1";
  let challengeMode: "reviewed_alfa" | "reviewed_brvo" | "abstained" | "unavailable" | "disabled" | "slow" = "reviewed_alfa";
  let simulatedDelayMs = 10;

  const phase2cDir = "/private/tmp/orbit-phase2c-evidence";
  await mkdir(phase2cDir, { recursive: true });

  page.on("pageerror", (err) => pageErrors.push(err.stack ?? err.message));
  await installTauriAndWsMock(page);

  await page.route("http://127.0.0.1:8000/**", async (route) => {
    const url = new URL(route.request().url());
    const key = `${route.request().method()} ${url.pathname}`;
    requestCounts.set(key, (requestCounts.get(key) ?? 0) + 1);
    const nowIso = new Date().toISOString();

    if (url.pathname === "/health") return route.fulfill({ status: 200, json: { status: "ok" } });
    if (url.pathname === "/session/status") return route.fulfill({ status: 200, json: { authenticated: true } });
    if (url.pathname === "/settings") return route.fulfill({ status: 200, json: { theme_mode: "dark" } });
    if (url.pathname === "/agent/status") {
      return route.fulfill({
        status: 200,
        json: {
          settings: {
            share_positions: false,
            memory_level: 0,
            connection: { provider: "openai", model: "gpt-5.4-mini", custom_images: false, custom_tools: false },
          },
          credential: "configured",
          credentials: { openai: "configured", openrouter: "missing", vercel: "missing" },
          supports_images: true,
          supports_tools: true,
          memory: null,
          cli_available: false,
          readiness: {
            effective_model: "gpt-5.4-mini",
            state: "available",
            retirement_date: null,
            replacement_candidate: null,
          },
          comparison_challenge_available: true,
        },
      });
    }
    if (url.pathname === "/agent/comparison/challenge") {
      const body = route.request().postDataJSON() as { request_id: string; selection: Record<string, unknown>; expected_provider: string; expected_model: string };
      capturedBodies.push(body);
      if (challengeMode === "slow") {
        await new Promise((r) => setTimeout(r, 1_500));
      } else if (simulatedDelayMs > 0) {
        await new Promise((r) => setTimeout(r, simulatedDelayMs));
      }
      if (challengeMode === "abstained") {
        return route.fulfill({
          status: 200,
          json: { request_id: body.request_id, status: "abstained", reason: "model_abstained", limitations: [] },
        });
      }
      if (challengeMode === "unavailable") {
        return route.fulfill({
          status: 200,
          json: { request_id: body.request_id, status: "unavailable", code: "provider_error" },
        });
      }
      if (challengeMode === "disabled") {
        return route.fulfill({
          status: 200,
          json: { request_id: body.request_id, status: "unavailable", code: "disabled" },
        });
      }
      if (challengeMode === "reviewed_brvo") {
        return route.fulfill({
          status: 200,
          json: {
            request_id: body.request_id,
            status: "reviewed",
            valid_until: "2099-12-13T16:00:00Z",
            finding: {
              objection_code: "peer_sector_stronger",
              selected_alias: "A",
              peer_alias: "B",
              supporting_fact_ids: ["sector_excess_greater:B:A"],
              counterpoint_fact_id: "rs_greater:A:B",
              recheck_code: "recheck_next_completed_sector_session",
              limitations: [],
            },
          },
        });
      }
      return route.fulfill({
        status: 200,
        json: {
          request_id: body.request_id,
          status: "reviewed",
          valid_until: "2099-12-13T16:00:00Z",
          finding: {
            objection_code: "peer_rs_stronger",
            selected_alias: "A",
            peer_alias: "B",
            supporting_fact_ids: ["rs_greater:B:A"],
            counterpoint_fact_id: "sector_excess_greater:A:B",
            recheck_code: "recheck_next_published_rs_update",
            limitations: [],
          },
        },
      });
    }
    return serveMarket(route, url, nowIso, rulesRevision, true);
  });

  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(`${baseURL}/ideas`, { waitUntil: "networkidle" });
  await expect(page.getByRole("button", { name: "Compare 3" })).toBeVisible({ timeout: 15_000 });

  // Open Why this setup? and mark chart SVG to verify continuity
  await page.getByRole("button", { name: "Why this setup?" }).click();
  await page.evaluate(() => {
    const svg = document.querySelector(".discovery-chart-svg") as (SVGElement & { __orbitMarker?: boolean }) | null;
    if (svg) svg.__orbitMarker = true;
  });

  // Expand Compare 3 -> zero challenge requests before deliberate action
  await page.getByRole("button", { name: "Compare 3" }).click();
  await expect(page.getByText(/What could weaken ALFA’s case\?/i)).toBeVisible();
  expect(requestCounts.get("POST /agent/comparison/challenge") ?? 0).toBe(0);

  // Pending state screenshot + Escape cancels pending challenge first
  challengeMode = "slow";
  await page.getByRole("button", { name: /Challenge comparison/i }).click();
  await expect(page.getByText("Checking the comparison…")).toBeVisible();
  await page.locator(".discovery-split").scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${phase2cDir}/pending-dark.png`, fullPage: false });
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: /Challenge comparison/i })).toBeFocused();
  await expect(page.getByRole("table", { name: "Setup comparison table" })).toBeVisible();

  // Reviewed state (ALFA selected -> BRVO RS objection + ALFA sector counterpoint)
  challengeMode = "reviewed_alfa";
  simulatedDelayMs = 10;
  await page.getByRole("button", { name: /Challenge comparison/i }).click();
  await expect(page.getByRole("heading", { name: "BRVO has stronger stock RS" })).toBeVisible();
  await expect(page.getByText(/97 vs 91/i)).toBeVisible();
  await expect(page.getByText(/ALFA’s sector leads by 1\.8 pp over five sessions\./i)).toBeVisible();
  await expect(page.getByText(/Does BRVO still lead when RS updates\?/i)).toBeVisible();
  await expect(page.getByText("Why first?")).toHaveCount(0);
  await expect(page.locator('td[data-challenge="objection"]')).toHaveText(/97/);
  await expect(page.locator('td[data-challenge="counterpoint"]')).toHaveText(/\+3\.2 pp/);
  await expect(page.getByRole("button", { name: "Hide rule details" })).toBeVisible();

  // Verify serialized body schema & zero leaked symbols/prices
  const lastBody = capturedBodies[capturedBodies.length - 1] as Record<string, unknown>;
  expect(Object.keys(lastBody).sort()).toEqual(["expected_model", "expected_provider", "request_id", "selection"]);
  const serialized = JSON.stringify(lastBody);
  expect(serialized).not.toContain("ALFA");
  expect(serialized).not.toContain("BRVO");
  expect(serialized).not.toContain("102.4");

  await page.locator(".setup-challenge-card").evaluate(async (el) => {
    await Promise.all(el.getAnimations().map((a) => a.finished));
  });
  await page.locator(".discovery-split").scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${phase2cDir}/reviewed-dark.png`, fullPage: false, animations: "disabled" });
  await checkChallengeContrast(page);

  // Light theme screenshot
  await page.evaluate(() => {
    document.documentElement.classList.remove("dark");
    document.documentElement.classList.add("light");
    document.querySelectorAll("[data-theme]").forEach((el) => el.setAttribute("data-theme", "light"));
  });
  await page.screenshot({ path: `${phase2cDir}/reviewed-light.png`, fullPage: false, animations: "disabled" });
  await checkChallengeContrast(page);

  // Dark theme & responsive widths 390, 1024, 1280, 1440
  await page.evaluate(() => {
    document.documentElement.classList.remove("light");
    document.documentElement.classList.add("dark");
    document.querySelectorAll("[data-theme]").forEach((el) => el.setAttribute("data-theme", "dark"));
  });
  for (const width of [390, 1024, 1280, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    expect(overflow, `Horizontal overflow at ${width}px`).toBe(false);
    if (width === 390) {
      await page.locator(".setup-comparison-pane").scrollIntoViewIfNeeded();
      await page.screenshot({ path: `${phase2cDir}/reviewed-390.png`, fullPage: false });
    }
  }
  await page.setViewportSize({ width: 1440, height: 1000 });

  // Measure 30 warm interactions: separate pending render and result render from simulated latency (0ms)
  simulatedDelayMs = 0;
  await page.evaluate(() => {
    const pane = document.querySelector<HTMLElement>(".setup-comparison-pane")!;
    pane.addEventListener("click", (event) => {
      if (!(event.target as Element).closest(".setup-challenge-trigger")) return;
      const start = performance.now();
      delete pane.dataset.pending;
      delete pane.dataset.reviewed;
      const observer = new MutationObserver(() => {
        if (pane.querySelector(".setup-challenge-pending") && !pane.dataset.pending) {
          pane.dataset.pending = String(performance.now() - start);
        }
        if (pane.querySelector(".setup-challenge-card")) {
          pane.dataset.reviewed = String(performance.now() - start);
          observer.disconnect();
        }
      });
      observer.observe(pane, { childList: true, subtree: true });
    }, { capture: true });
  });
  const pendingLatencies: number[] = [];
  const resultLatencies: number[] = [];
  for (let i = 0; i < 30; i += 1) {
    await page.getByRole("button", { name: "Dismiss Agent challenge" }).click();
    await page.getByRole("button", { name: /Challenge comparison/i }).waitFor({ state: "visible" });
    await page.getByRole("button", { name: /Challenge comparison/i }).click();
    await page.getByRole("heading", { name: "BRVO has stronger stock RS" }).waitFor({ state: "visible" });
    const [tPending, tResult] = await page.locator(".setup-comparison-pane").evaluate(
      el => [Number(el.getAttribute("data-pending") ?? NaN), Number(el.getAttribute("data-reviewed") ?? NaN)],
    );
    expect(tPending).toBeGreaterThanOrEqual(0);
    expect(tResult).toBeGreaterThanOrEqual(tPending);
    pendingLatencies.push(tPending);
    resultLatencies.push(tResult);
  }
  pendingLatencies.sort((a, b) => a - b);
  resultLatencies.sort((a, b) => a - b);
  const p50Pend = pendingLatencies[Math.floor(pendingLatencies.length * 0.5)];
  const p95Pend = pendingLatencies[Math.floor(pendingLatencies.length * 0.95)];
  const p50Res = resultLatencies[Math.floor(resultLatencies.length * 0.5)];
  const p95Res = resultLatencies[Math.floor(resultLatencies.length * 0.95)];
  console.log(`PHASE2C_METRICS pending_p50_ms=${p50Pend.toFixed(2)} pending_p95_ms=${p95Pend.toFixed(2)} result_p50_ms=${p50Res.toFixed(2)} result_p95_ms=${p95Res.toFixed(2)} samples=30`);

  // Verify chart SVG preserved across all 30 interactions
  const chartPreserved = await page.evaluate(() => {
    const svg = document.querySelector(".discovery-chart-svg") as (SVGElement & { __orbitMarker?: boolean }) | null;
    return svg?.__orbitMarker === true;
  });
  expect(chartPreserved).toBe(true);

  // Dismiss -> focus returns to Challenge comparison
  await page.getByRole("button", { name: "Dismiss Agent challenge" }).click();
  await expect(page.getByRole("button", { name: /Challenge comparison/i })).toBeFocused();

  // Select BRVO (2nd/non-leading) -> ALFA sector objection + BRVO RS counterpoint
  await page.getByRole("button", { name: "Close setup comparison" }).click();
  await page.getByRole("option", { name: /BRVO/i }).click();
  await page.getByRole("button", { name: "Compare 3" }).click();
  challengeMode = "reviewed_brvo";
  await page.getByRole("button", { name: /Challenge comparison/i }).click();
  await expect(page.getByRole("heading", { name: "ALFA has stronger 5D sector excess" })).toBeVisible();
  await expect(page.getByText(/Does ALFA’s sector still lead after the next completed session\?/i)).toBeVisible();
  await expect(page.locator('td[data-challenge="objection"]')).toHaveText(/\+3\.2 pp/);
  await expect(page.locator('td[data-challenge="counterpoint"]')).toHaveText(/97/);

  // Abstained state
  await page.getByRole("button", { name: "Dismiss Agent challenge" }).click();
  challengeMode = "abstained";
  await page.getByRole("button", { name: /Challenge comparison/i }).click();
  await expect(page.locator(".setup-challenge-inline").getByText("No additional objection")).toBeVisible();
  await page.screenshot({ path: `${phase2cDir}/abstained-dark.png`, fullPage: false });
  await page.getByRole("button", { name: "Dismiss challenge notice" }).click();

  // Unavailable state
  challengeMode = "unavailable";
  await page.getByRole("button", { name: /Challenge comparison/i }).click();
  await expect(page.locator(".setup-challenge-inline").getByText("Challenge unavailable")).toBeVisible();
  await page.screenshot({ path: `${phase2cDir}/unavailable-dark.png`, fullPage: false });
  await page.getByRole("button", { name: "Dismiss challenge notice" }).click();

  // Evidence changed state clears review
  challengeMode = "reviewed_brvo";
  await page.getByRole("button", { name: /Challenge comparison/i }).click();
  await expect(page.getByRole("heading", { name: "ALFA has stronger 5D sector excess" })).toBeVisible();
  rulesRevision = "rev-2";
  await expect(page.getByRole("heading", { name: "Evidence changed" })).toBeVisible({ timeout: 25_000 });
  await expect(page.locator('td[data-challenge]')).toHaveCount(0);
  await page.screenshot({ path: `${phase2cDir}/changed-dark.png`, fullPage: false });
  await page.getByRole("button", { name: "Refresh comparison" }).click();

  // Disabled reply removes trigger for capability
  challengeMode = "disabled";
  await page.getByRole("button", { name: /Challenge comparison/i }).click();
  await expect(page.locator(".setup-challenge-inline").getByText("Agent challenges are currently disabled.")).toBeVisible();
  await expect(page.getByRole("button", { name: /Challenge comparison/i })).toHaveCount(0);
  await page.screenshot({ path: `${phase2cDir}/disabled-dark.png`, fullPage: false });

  // Reduced motion check
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(page.locator(".setup-challenge-inline")).toHaveCSS("animation-name", "none");

  // Verify zero chat, holdings, model, order, or draft calls
  for (const [key, count] of requestCounts) {
    if (/\/agent\/turn|\/agent\/models|\/agent\/thesis|\/agent\/critique|\/orders|\/plans|\/positions/i.test(key)) {
      expect(count, `Unexpected request ${key}`).toBe(0);
    }
  }
  expect(capturedBodies).toHaveLength(37);
  expect(requestCounts.get("POST /agent/comparison/challenge")).toBe(37);
  console.log(`PHASE2C_REQUESTS ${JSON.stringify(Object.fromEntries(requestCounts))}`);
  expect(pageErrors).toEqual([]);
});

test("Agent reviews setup, chart, saved plan and scenario without automatic provider or order calls", async ({ page }) => {
  await installTauriAndWsMock(page);
  await verifyAgentReview(page, baseURL, serveMarket);
});
