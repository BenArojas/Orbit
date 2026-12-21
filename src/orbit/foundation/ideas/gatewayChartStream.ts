import type { Page } from "@playwright/test";
import { get, type IncomingMessage, type ServerResponse } from "node:http";

export function forwardChartStream(request: IncomingMessage, response: ServerResponse, apiURL: string) {
  const url = new URL(request.url ?? "/", "http://localhost");
  if (request.method !== "GET" || !/^\/engine\/chart\/\d+\/stream$/.test(url.pathname)) return false;
  const upstream = get(apiURL + url.pathname + url.search, {
    headers: { "x-orbit-session": request.headers["x-orbit-session"] ?? "" },
  }, (stream) => {
    response.writeHead(stream.statusCode ?? 502, {
      "Content-Type": "application/x-ndjson",
      "Cache-Control": "no-store",
    });
    stream.on("error", () => response.destroy());
    stream.pipe(response);
  });
  upstream.on("error", () => response.destroy());
  response.on("close", () => upstream.destroy());
  return true;
}

export function useSameOriginChartStream() {
  const original = window.fetch.bind(window);
  window.fetch = (input, init) => {
    const url = new URL(input instanceof Request ? input.url : input, location.href);
    if (url.origin === "http://127.0.0.1:8000" && /^\/engine\/chart\/\d+\/stream$/.test(url.pathname)) {
      return original(url.pathname + url.search, init);
    }
    return original(input, init);
  };
}

export async function routeGatewayRequests(page: Page, apiURL: string, secret: string,
  captured: Record<string, unknown>, mutations: string[]) {
  await page.route("http://127.0.0.1:8000/**", async (route) => {
    const url = new URL(route.request().url());
    const headers: Record<string, string> = { ...route.request().headers(), "x-orbit-session": secret };
    delete headers.origin;
    const response = await route.fetch({ url: `${apiURL}${url.pathname}${url.search}`, headers, timeout: 120_000 });
    if (route.request().method() === "GET") captured[`${url.pathname}${url.search}`] = response.headers()["content-type"]?.includes("application/json") ? await response.json() : { status: response.status(), error: await response.text() };
    else mutations.push(url.pathname);
    await route.fulfill({ response });
  });
}
