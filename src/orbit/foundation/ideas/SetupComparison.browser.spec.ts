import { test, expect, type Page } from "@playwright/test";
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
    if (url.pathname === "/broker/status") {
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
    if (url.pathname === "/market/assessment") {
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
    if (url.pathname === "/engine/playbooks") {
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
    if (url.pathname === "/engine/candidates") {
      return route.fulfill({
        status: 200,
        json: {
          items: [
            { conid: 101, symbol: "ALFA", name: "Alfa Corp", lists: ["focus"], leader: true },
            { conid: 102, symbol: "BRVO", name: "Bravo Energy", lists: ["focus"], leader: true },
            { conid: 103, symbol: "CHRL", name: "Charlie Ind", lists: [], leader: true },
          ],
          watchlists: [{ id: "focus", name: "Focus" }],
          rs: {
            status: "available",
            source_revision: "rs-1",
            source_published_at: nowIso,
            fetched_at: nowIso,
            evidence_session: "2026-12-12",
            items: [
              { conid: 101, symbol: "ALFA", company_name: "Alfa Corp", sector: "Technology", raw_strength: 1.3, source_price: 102.4, avg_volume_50: 2e7, source_rank: 2, published_percentile: 91 },
              { conid: 102, symbol: "BRVO", company_name: "Bravo Energy", sector: "Energy", raw_strength: 1.5, source_price: 68.25, avg_volume_50: 1.5e7, source_rank: 1, published_percentile: 97 },
              { conid: 103, symbol: "CHRL", company_name: "Charlie Ind", sector: "Industrials", raw_strength: 1.2, source_price: 81.5, avg_volume_50: 1.2e7, source_rank: 3, published_percentile: 88 },
            ],
          },
        },
      });
    }
    if (url.pathname === "/sectors/rotation-strip") {
      return route.fulfill({
        status: 200,
        json: [
          { symbol: "XLK", name: "Technology", conid: 1, rs_1w: 3.2, rs_1m: 4.1, rs_3m: 6.2, rs_intraday: 0.4, ret_1w: 4.0, ret_1m: 5.0, ret_3m: 7.0, ret_intraday: 0.5, coverage: "available", session_date: "2026-12-12" },
          { symbol: "XLE", name: "Energy", conid: 2, rs_1w: 1.4, rs_1m: 2.0, rs_3m: 3.1, rs_intraday: 0.2, ret_1w: 2.0, ret_1m: 2.5, ret_3m: 4.0, ret_intraday: 0.2, coverage: "available", session_date: "2026-12-12" },
          { symbol: "XLI", name: "Industrials", conid: 3, rs_1w: 0.6, rs_1m: 1.1, rs_3m: 2.0, rs_intraday: 0.1, ret_1w: 1.0, ret_1m: 1.5, ret_3m: 2.5, ret_intraday: 0.1, coverage: "available", session_date: "2026-12-12" },
        ],
      });
    }
    if (url.pathname === "/scanner/board") {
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
            { conid: 101, symbol: "ALFA", company_name: "Alfa Corp", provider_rank: 1, scan_value: "+2.1%" },
            { conid: 102, symbol: "BRVO", company_name: "Bravo Energy", provider_rank: 2, scan_value: "+0.8%" },
            { conid: 103, symbol: "CHRL", company_name: "Charlie Ind", provider_rank: 3, scan_value: "+1.3%" },
          ],
        },
      });
    }
    if (url.pathname === "/scanner/evidence") {
      const body = route.request().postDataJSON() as { conids: number[]; connection_id: string; snapshot_id?: string | null };
      const all: Record<number, ReturnType<typeof makeEvidenceItem>> = {
        101: makeEvidenceItem(101, "ALFA", "XLK", 91, 102.4, 100),
        102: makeEvidenceItem(102, "BRVO", "XLE", 97, 68.25, 68),
        103: makeEvidenceItem(103, "CHRL", "XLI", 88, 81.5, 80),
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
    if (url.pathname === "/scanner/prices") {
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
    if (url.pathname === "/scanner/presets") {
      return route.fulfill({
        status: 200,
        json: [{ id: "top_gainers", label: "Top Gainers", description: "Top gainers", scan_code: "TOP_PERC_GAIN", location_code: "STK.US.MAJOR", instrument: "STK" }],
      });
    }
    return route.fulfill({ status: 404, json: { detail: "not mocked" } });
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
