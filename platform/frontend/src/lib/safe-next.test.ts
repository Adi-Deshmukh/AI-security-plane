import { describe, expect, it } from "vitest";

import { safeNextPath } from "./safe-next";

describe("safeNextPath", () => {
  it.each(["/settings", "/settings?tab=ai", "/", "/repositories#x"])("keeps %s", (raw) => {
    expect(safeNextPath(raw)).toBe(raw);
  });

  it.each([
    "//evil.example",
    "/\\evil.example",
    "https://evil.example",
    "javascript:alert(1)",
    "evil",
    "",
    null,
    "/ok\nHeader: x",
    "/a\\b",
    "/\t/evil.example",
  ])("rejects %j", (raw) => {
    expect(safeNextPath(raw)).toBe("/");
  });
});
