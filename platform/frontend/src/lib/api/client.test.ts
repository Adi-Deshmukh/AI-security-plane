import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { getCsrfToken, setCsrfToken } from "@/lib/auth";
import * as navigation from "@/lib/navigation";
import { queryClient } from "@/lib/query-client";

import { api } from "./client";

function problem(status: number, extra: Record<string, unknown> = {}, headers = {}): Response {
  return new Response(JSON.stringify({ title: "x", status, ...extra }), {
    status,
    headers: { "Content-Type": "application/problem+json", ...headers },
  });
}

describe("api client", () => {
  const redirect = vi.fn();

  beforeEach(() => {
    vi.spyOn(navigation, "hardRedirect").mockImplementation(redirect);
    setCsrfToken("csrf-123");
  });

  afterEach(() => {
    redirect.mockReset();
    setCsrfToken(null);
    vi.unstubAllGlobals();
  });

  it("on 401 clears the query cache and CSRF token and redirects with a safe next", async () => {
    window.history.pushState({}, "", "/settings?tab=ai");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(problem(401)));
    const clear = vi.spyOn(queryClient, "clear");

    await api.GET("/api/v1/settings");

    expect(clear).toHaveBeenCalledTimes(1);
    expect(getCsrfToken()).toBeNull();
    expect(redirect).toHaveBeenCalledWith("/login?reason=expired&next=%2Fsettings%3Ftab%3Dai");
  });

  it("does not redirect on a 401 from the login call", async () => {
    window.history.pushState({}, "", "/login");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(problem(401)));
    const clear = vi.spyOn(queryClient, "clear");

    await api.POST("/api/v1/auth/login", { body: { email: "a@b.co", password: "pw" } });

    expect(redirect).not.toHaveBeenCalled();
    expect(clear).not.toHaveBeenCalled();
    expect(getCsrfToken()).toBe("csrf-123");
  });

  it("does not redirect when already on /login", async () => {
    window.history.pushState({}, "", "/login");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(problem(401)));
    await api.GET("/api/v1/auth/me");
    expect(redirect).not.toHaveBeenCalled();
  });

  it("sends X-CSRF-Token on writes but not on reads", async () => {
    const fetchMock = vi.fn().mockImplementation(() => Promise.resolve(new Response(null, { status: 204 })));
    vi.stubGlobal("fetch", fetchMock);

    await api.POST("/api/v1/auth/logout");
    await api.GET("/api/v1/auth/csrf");

    const [write, read] = fetchMock.mock.calls.map((c) => c[0] as Request);
    expect(write.headers.get("X-CSRF-Token")).toBe("csrf-123");
    expect(read.headers.get("X-CSRF-Token")).toBeNull();
  });
});
