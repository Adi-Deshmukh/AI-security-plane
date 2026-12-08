import { describe, expect, it } from "vitest";

import { decideRedirect } from "./proxy-logic";

describe("decideRedirect", () => {
  it("sends unauthenticated visitors to /login", () => {
    expect(decideRedirect("/", false)).toBe("/login");
    expect(decideRedirect("/settings", false)).toBe("/login");
    expect(decideRedirect("/findings", false)).toBe("/login");
  });

  it("lets visitors with a session cookie through", () => {
    expect(decideRedirect("/", true)).toBeNull();
    expect(decideRedirect("/settings", true)).toBeNull();
  });

  it("keeps authenticated visitors off /login", () => {
    expect(decideRedirect("/login", true)).toBe("/");
    expect(decideRedirect("/login", false)).toBeNull();
  });

  it("keeps /login reachable once the backend has rejected the session (FE-CR-01)", () => {
    // handleUnauthorized sends a dead session to /login?reason=expired; bouncing that back to /
    // with a stale cookie would loop forever.
    expect(decideRedirect("/login", true, "?reason=expired")).toBeNull();
    expect(decideRedirect("/login", true, "?reason=expired&next=%2Fsettings")).toBeNull();
    expect(decideRedirect("/login", true, "?next=%2Fsettings&reason=expired")).toBeNull();
  });

  it("still keeps a plain /login visit with a cookie off the form", () => {
    expect(decideRedirect("/login", true, "")).toBe("/");
    expect(decideRedirect("/login", true, "?next=%2Fsettings")).toBe("/");
    expect(decideRedirect("/login", true, "?reason=other")).toBe("/");
  });

  it("never redirects API, Next internals or static files", () => {
    expect(decideRedirect("/api/v1/health/live", false)).toBeNull();
    expect(decideRedirect("/_next/static/x.js", false)).toBeNull();
    expect(decideRedirect("/favicon.ico", false)).toBeNull();
  });
});
