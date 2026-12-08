#!/usr/bin/env node
// Same-origin proxy smoke check: drives the FastAPI backend THROUGH the Next.js /api rewrite.
//
// Usage:  AISCP_SMOKE_PASSWORD=... node platform/scripts/smoke-proxy.mjs <baseUrl> <email>
//         e.g. node platform/scripts/smoke-proxy.mjs http://localhost:3000 e2e-admin@aiscp.local
//
// The password is read from the environment only (never argv). Prints one line per step and
// never prints secret values (password, session token, CSRF token or the canary credential).
// Exits 0 only if every step passes; otherwise exits 1 naming the failing step.

import { randomBytes } from "node:crypto";

const [baseArg, email] = process.argv.slice(2);
const password = process.env.AISCP_SMOKE_PASSWORD ?? "";

if (!baseArg || !email) {
  console.error("usage: node smoke-proxy.mjs <baseUrl> <email>  (password in AISCP_SMOKE_PASSWORD)");
  process.exit(2);
}
if (password === "") {
  console.error("AISCP_SMOKE_PASSWORD is not set");
  process.exit(2);
}

const baseUrl = baseArg.replace(/\/+$/, "");
const origin = new URL(baseUrl).origin;
const TIMEOUT_MS = 15_000;

const ALPHANUM = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789";
function randomToken(length) {
  const bytes = randomBytes(length);
  let out = "";
  for (const byte of bytes) out += ALPHANUM[byte % ALPHANUM.length];
  return out;
}

class StepError extends Error {}

/** Minimal cookie jar: name -> value, updated from Set-Cookie headers. */
const jar = new Map();

function absorbCookies(response) {
  for (const header of response.headers.getSetCookie()) {
    const [pair, ...attributes] = header.split(";");
    const eq = pair.indexOf("=");
    if (eq <= 0) continue;
    const name = pair.slice(0, eq).trim();
    const value = pair.slice(eq + 1).trim();
    const expired = attributes.some((attr) => /^\s*max-age\s*=\s*0\s*$/i.test(attr));
    if (value === "" || value === '""' || expired) jar.delete(name);
    else jar.set(name, value);
  }
}

function cookieHeader(cookies = jar) {
  return [...cookies].map(([name, value]) => `${name}=${value}`).join("; ");
}

async function call(method, path, { body, csrf, cookies } = {}) {
  const headers = { Origin: origin, Accept: "application/json" };
  const cookie = cookieHeader(cookies ?? jar);
  if (cookie) headers.Cookie = cookie;
  if (csrf) headers["X-CSRF-Token"] = csrf;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(`${baseUrl}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    redirect: "manual",
    signal: AbortSignal.timeout(TIMEOUT_MS),
  });
  if (!cookies) absorbCookies(response);
  const text = await response.text();
  return { status: response.status, headers: response.headers, text };
}

function expectStatus(result, expected) {
  if (result.status !== expected) {
    throw new StepError(`expected HTTP ${expected}, got ${result.status}`);
  }
}

function json(result) {
  try {
    return JSON.parse(result.text);
  } catch {
    throw new StepError("response body is not JSON");
  }
}

const steps = [];
const step = (name, fn) => steps.push({ name, fn });

const state = { csrf: "", canary: `ghp_${randomToken(36)}`, sessionCookies: null };

function assertNoCanary(result) {
  if (result.text.includes(state.canary)) {
    throw new StepError("response body contains the canary credential");
  }
}

step("GET /api/v1/health/live = 200", async () => {
  expectStatus(await call("GET", "/api/v1/health/live"), 200);
});

step("GET /api/v1/health/ready = 200 ready", async () => {
  const result = await call("GET", "/api/v1/health/ready");
  expectStatus(result, 200);
  if (json(result).status !== "ready") throw new StepError("status is not 'ready'");
});

step("GET /api/v1/settings without cookie = 401 problem+json", async () => {
  const result = await call("GET", "/api/v1/settings", { cookies: new Map() });
  expectStatus(result, 401);
  const type = result.headers.get("content-type") ?? "";
  if (!type.startsWith("application/problem+json")) {
    throw new StepError(`content-type is '${type}', expected application/problem+json`);
  }
});

step("POST /api/v1/auth/login = 200 with Set-Cookie", async () => {
  const result = await call("POST", "/api/v1/auth/login", { body: { email, password } });
  expectStatus(result, 200);
  if (result.headers.getSetCookie().length === 0) throw new StepError("no Set-Cookie header");
  if (jar.size === 0) throw new StepError("Set-Cookie did not yield a session cookie");
  const body = json(result);
  if (typeof body.csrf_token !== "string" || body.csrf_token === "") {
    throw new StepError("login response has no csrf_token");
  }
  state.csrf = body.csrf_token;
  state.sessionCookies = new Map(jar);
});

step("GET /api/v1/auth/me = admin email", async () => {
  const result = await call("GET", "/api/v1/auth/me");
  expectStatus(result, 200);
  if (json(result).email !== email.trim().toLowerCase()) throw new StepError("email mismatch");
});

step("PUT github_pat without X-CSRF-Token = 403", async () => {
  const result = await call("PUT", "/api/v1/settings/credentials/github_pat", {
    body: { value: state.canary },
  });
  expectStatus(result, 403);
  assertNoCanary(result);
});

step("PUT github_pat with X-CSRF-Token = 200 configured", async () => {
  const result = await call("PUT", "/api/v1/settings/credentials/github_pat", {
    body: { value: state.canary },
    csrf: state.csrf,
  });
  expectStatus(result, 200);
  assertNoCanary(result);
  const body = json(result);
  if (body.configured !== true) throw new StepError("credential not reported as configured");
});

step("GET /api/v1/settings body lacks the canary", async () => {
  const result = await call("GET", "/api/v1/settings");
  expectStatus(result, 200);
  assertNoCanary(result);
  if (json(result).github?.configured !== true) throw new StepError("github not configured");
});

step("DELETE github_pat = 204", async () => {
  const result = await call("DELETE", "/api/v1/settings/credentials/github_pat", {
    csrf: state.csrf,
  });
  expectStatus(result, 204);
});

step("POST /api/v1/auth/logout = 204", async () => {
  expectStatus(await call("POST", "/api/v1/auth/logout", { csrf: state.csrf }), 204);
});

step("GET /api/v1/auth/me with the old session cookie = 401 (revoked)", async () => {
  // Replays the pre-logout cookie: proves server-side revocation, not just cookie clearing.
  const result = await call("GET", "/api/v1/auth/me", { cookies: state.sessionCookies });
  expectStatus(result, 401);
});

let failed = false;
for (const { name, fn } of steps) {
  try {
    await fn();
    console.log(`PASS  ${name}`);
  } catch (error) {
    // Network errors (e.g. "fetch failed") carry no request bodies or headers in the message.
    const reason =
      error instanceof StepError ? error.message : `${error?.name ?? "Error"}: ${error?.message}`;
    console.log(`FAIL  ${name}: ${reason}`);
    failed = true;
    break;
  }
}

if (failed) {
  process.exit(1);
}
console.log(`smoke-proxy: all ${steps.length} steps passed via ${origin}/api`);
