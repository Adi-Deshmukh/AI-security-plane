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

  it("never redirects API, Next internals or static files", () => {
    expect(decideRedirect("/api/v1/health/live", false)).toBeNull();
    expect(decideRedirect("/_next/static/x.js", false)).toBeNull();
    expect(decideRedirect("/favicon.ico", false)).toBeNull();
  });
});
