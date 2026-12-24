/**
 * Deep sidecar transport runtime.
 *
 * This is the only frontend module that owns base URL construction, fetch,
 * JSON/no-content parsing, ApiError construction, abort passthrough, and
 * offline error translation.
 *
 * Product API modules should call sidecarRequest from here and should
 * not call fetch directly.
 */


import { API_BASE } from "@/config/endpoints";
import { isTauri } from "@tauri-apps/api/core";
import { sessionHeaders } from "./sidecarSession";
import { ensureOnline, NetworkOfflineError, showOfflineToast } from "./network";

// ── API Error ───────────────────────────────────────────────

export class ApiError extends Error {
  constructor(
    public status: number,
    public body: Record<string, unknown>,
  ) {
    const detail = body.detail;
    const detailMessage = detail && typeof detail === "object" && !Array.isArray(detail)
      ? (detail as Record<string, unknown>).message
      : undefined;
    super(
      (typeof body.message === "string" && body.message) ||
      (typeof detailMessage === "string" && detailMessage) ||
      `API error ${status}`,
    );
    this.name = "ApiError";
  }
}

async function* ndjson<T>(body: ReadableStream<Uint8Array>): AsyncGenerator<T> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffered = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      buffered += decoder.decode(value, { stream: !done });
      let newline = buffered.indexOf("\n");
      while (newline >= 0) {
        if (newline > 65_536) throw new Error("Sidecar stream frame too large");
        const line = buffered.slice(0, newline);
        buffered = buffered.slice(newline + 1);
        if (line) yield JSON.parse(line) as T;
        newline = buffered.indexOf("\n");
      }
      if (buffered.length > 65_536) throw new Error("Sidecar stream frame too large");
      if (done) {
        if (buffered.trim()) throw new Error("Incomplete sidecar stream frame");
        return;
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

export async function* sidecarStream<T>(path: string, signal: AbortSignal): AsyncGenerator<T> {
  ensureOnline();
  const headers = isTauri() ? await sessionHeaders() : {};
  const response = await fetch(`${API_BASE}${path}`, { headers, signal });
  if (!response.ok) throw new ApiError(response.status, {});
  if (!response.body) throw new Error("Sidecar stream unavailable");
  yield* ndjson<T>(response.body);
}

export async function* sidecarPostStream<T>(
  path: string,
  body: unknown,
  signal?: AbortSignal,
): AsyncGenerator<T> {
  ensureOnline();
  const authenticated = isTauri() ? await sessionHeaders() : {};
  const response = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: { ...authenticated, "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  if (!response.ok) throw new ApiError(response.status, {});
  if (!response.body) throw new Error("Sidecar stream unavailable");
  yield* ndjson<T>(response.body);
}

export async function sidecarText(path: string, signal?: AbortSignal): Promise<string> {
  ensureOnline();
  const headers = isTauri() ? await sessionHeaders() : {};
  const response = await fetch(`${API_BASE}${path}`, { headers, signal });
  if (!response.ok) throw new ApiError(response.status, {});
  return response.text();
}

export async function sidecarRequest<T>(
  method: string,
  path: string,
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  // Phase 8.1-F — fast-fail if the browser already knows we're offline.
  // Skips the fetch + retry chain entirely and surfaces the toast
  // immediately rather than making the user wait ~3.5 s for the
  // backend's retry budget to drain.
  ensureOnline();

  const url = `${API_BASE}${path}`;
  const authenticated = isTauri() ? await sessionHeaders() : {};
  const options: RequestInit = {
    method,
    // Only attach Content-Type for requests that carry a body.
    // Body-less GETs with Content-Type trigger an OPTIONS preflight on every
    // poll cycle (e.g. /gateway/status, /orbit/session/mode), which floods
    // the backend console with 400 noise.
    headers: body !== undefined ? { ...authenticated, "Content-Type": "application/json" } : authenticated,
    signal,
  };
  if (body !== undefined) {
    options.body = JSON.stringify(body);
  }

  try {
    const res = await fetch(url, options);
    let data: unknown;
    if (res.status !== 204) {
      try {
        data = await res.json();
      } catch (err) {
        if (res.ok) {
          return undefined as T;
        }
        data = {
          message:
            err instanceof Error
              ? err.message
              : `API error ${res.status}`,
        };
      }
    }

    if (!res.ok) {
      const body =
        data && typeof data === "object" && !Array.isArray(data)
          ? (data as Record<string, unknown>)
          : { message: `API error ${res.status}` };
      throw new ApiError(res.status, body);
    }
    return data as T;
  } catch (err) {
    // Caller cancelled the request (TanStack Query unmount, key supersession,
    // route change). Rethrow without the offline-check chain so cancellation
    // doesn't surface a misleading "you're offline" toast.
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err;
    }
    // `fetch()` throws a TypeError on network failure (DNS, no route,
    // sidecar down, etc.). If we've since gone offline, upgrade the
    // error so retry logic skips it and the singleton toast fires.
    if (err instanceof TypeError && typeof navigator !== "undefined" && navigator.onLine === false) {
      showOfflineToast();
      throw new NetworkOfflineError();
    }
    throw err;
  }
}
