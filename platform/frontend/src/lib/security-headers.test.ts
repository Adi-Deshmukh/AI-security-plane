import { describe, expect, it } from "vitest";

import nextConfig from "../../next.config";

describe("next.config security headers", () => {
  it("applies the baseline security headers to every path", async () => {
    expect(nextConfig.headers).toBeTypeOf("function");
    const entries = await nextConfig.headers!();
    const entry = entries.find((e) => e.source === "/:path*");
    expect(entry).toBeDefined();
    const map = new Map(entry!.headers.map((h) => [h.key, h.value]));
    expect(map.get("X-Content-Type-Options")).toBe("nosniff");
    expect(map.get("X-Frame-Options")).toBe("DENY");
    expect(map.get("Content-Security-Policy")).toContain("frame-ancestors 'none'");
    expect(map.get("Referrer-Policy")).toBe("strict-origin-when-cross-origin");
  });

  it("does not advertise the framework and proxies /api to the backend", async () => {
    expect(nextConfig.poweredByHeader).toBe(false);
    const rules = await nextConfig.rewrites!();
    const list = Array.isArray(rules) ? rules : rules.beforeFiles;
    expect(list).toContainEqual({
      source: "/api/:path*",
      destination: "http://127.0.0.1:8000/api/:path*",
    });
  });
});
