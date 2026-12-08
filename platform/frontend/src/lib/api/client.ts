import createClient, { type Middleware } from "openapi-fetch";

import { getCsrfToken, setCsrfToken } from "@/lib/auth";
import { hardRedirect } from "@/lib/navigation";
import { EXPIRED_REASON_QUERY } from "@/lib/proxy-logic";
import { queryClient } from "@/lib/query-client";

import { problemFrom } from "./problem";
import type { paths } from "./schema";

const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);
const LOGIN_PATH = "/api/v1/auth/login";

/**
 * Handles a 401: drop all cached data and the CSRF token, then go to /login.
 * `reason=expired` tells the proxy to show the login form even if a (dead) session cookie is
 * still present, so a rejected session can never bounce between /login and / (FE-CR-01).
 */
export function handleUnauthorized(requestPath: string): void {
  if (requestPath === LOGIN_PATH) return;
  if (typeof window === "undefined") return;
  if (window.location.pathname === "/login") return;
  setCsrfToken(null);
  queryClient.clear();
  const here = window.location.pathname + window.location.search;
  hardRedirect(`/login?${EXPIRED_REASON_QUERY}&next=${encodeURIComponent(here)}`);
}

export const sessionMiddleware: Middleware = {
  onRequest({ request }) {
    if (!SAFE_METHODS.has(request.method.toUpperCase())) {
      const token = getCsrfToken();
      if (token) request.headers.set("X-CSRF-Token", token);
    }
    return request;
  },
  onResponse({ request, response }) {
    if (response.status === 401) handleUnauthorized(new URL(request.url).pathname);
    return undefined;
  },
};

// The browser only ever talks to its own origin; Next rewrites /api/* to the backend.
export const api = createClient<paths>({
  baseUrl: typeof window === "undefined" ? "" : window.location.origin,
  credentials: "same-origin",
  // Resolve fetch at call time so it can be replaced (tests, instrumentation).
  fetch: (request) => globalThis.fetch(request),
});
api.use(sessionMiddleware);

/** Resolves with `data`, or throws an ApiError built from the problem document. */
export async function unwrap<T>(
  result: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await result;
  if (!response.ok) throw problemFrom(response, error);
  return data as T;
}
