import { fireEvent, render, screen } from "@testing-library/react";
import fs from "node:fs";
import path from "node:path";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { jsonResponse } from "@/test-utils";

import { UnifiedDiff, parseUnifiedDiff } from "./unified-diff";

const toastSuccess = vi.fn();
vi.mock("sonner", () => ({ toast: { success: (msg: string) => toastSuccess(msg) } }));

// Single source of truth: the golden diff the backend diff builder is tested against.
const GOLDEN = fs.readFileSync(
  path.resolve(__dirname, "../../../../backend/tests/unit/remediation/golden/simple.diff"),
  "utf8",
);

beforeEach(() => {
  toastSuccess.mockClear();
});

describe("parseUnifiedDiff", () => {
  it("parses the backend golden diff with line numbers from the hunk header", () => {
    const parsed = parseUnifiedDiff(GOLDEN);
    expect(parsed).not.toBeNull();
    if (!parsed) return;
    expect(parsed.path).toBe("src/app/config.py");
    expect(parsed.added).toBe(1);
    expect(parsed.removed).toBe(1);
    expect(parsed.rows.filter((row) => row.kind === "hunk")).toHaveLength(1);

    const removed = parsed.rows.find((row) => row.kind === "del");
    expect(removed).toMatchObject({ oldNo: 5, newNo: null });
    expect(removed?.text).toBe('API_KEY = "AKIACANARYTEST000001"');

    const added = parsed.rows.find((row) => row.kind === "add");
    expect(added).toMatchObject({ oldNo: null, newNo: 5 });
    expect(added?.text).toBe('API_KEY = os.environ["API_KEY"]');

    const firstContext = parsed.rows.find((row) => row.kind === "ctx");
    expect(firstContext).toMatchObject({ oldNo: 2, newNo: 2 });
  });

  it("returns null for input that is not a unified diff", () => {
    expect(parseUnifiedDiff("just some text\nwith no header")).toBeNull();
  });
});

describe("UnifiedDiff", () => {
  it("renders signs, sr-only labels and consumes the file header", () => {
    const { container } = render(<UnifiedDiff diff={GOLDEN} path="src/app/config.py" />);
    expect(screen.getByText("src/app/config.py")).toBeInTheDocument();
    expect(screen.getByText("+1")).toBeInTheDocument();
    expect(screen.getByText("−1")).toBeInTheDocument();
    expect(screen.getByText("Added line:")).toBeInTheDocument();
    expect(screen.getByText("Removed line:")).toBeInTheDocument();
    expect(container.textContent).not.toContain("--- a/");
    expect(container.textContent).not.toContain("+++ b/");
    expect(screen.getByLabelText("Proposed diff for src/app/config.py")).toHaveAttribute(
      "tabindex",
      "0",
    );
  });

  it("renders an HTML payload literally with no element injection", () => {
    const payload = "<img src=x onerror=alert(1)>";
    const diff = `--- a/x.py\n+++ b/x.py\n@@ -1,1 +1,1 @@\n-${payload}\n+${payload}\n`;
    const { container } = render(<UnifiedDiff diff={diff} path="x.py" />);
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getAllByText(payload).length).toBe(2);
  });

  it("renders a no-newline marker row", () => {
    const diff =
      "--- a/x.py\n+++ b/x.py\n@@ -1,1 +1,1 @@\n-old\n+new\n\\ No newline at end of file\n";
    const { container } = render(<UnifiedDiff diff={diff} path="x.py" />);
    expect(container.textContent).toContain("\\ No newline at end of file");
  });

  it("falls back to plain text rows when the input cannot be parsed", () => {
    render(<UnifiedDiff diff={"not a diff\nsecond line"} path="x.py" />);
    expect(screen.getByText("Diff shown as plain text.")).toBeInTheDocument();
    expect(screen.getByText("not a diff")).toBeInTheDocument();
    expect(screen.getByText("second line")).toBeInTheDocument();
  });

  it("copies the raw diff and toasts on the copy button", () => {
    const writeText = vi.fn(async () => undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    render(<UnifiedDiff diff={GOLDEN} path="src/app/config.py" />);
    fireEvent.click(screen.getByLabelText("Copy diff"));
    expect(writeText).toHaveBeenCalledWith(GOLDEN);
    expect(toastSuccess).toHaveBeenCalledWith("Diff copied.");
  });
});
