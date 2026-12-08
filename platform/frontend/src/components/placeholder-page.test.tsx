import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { PlaceholderPage } from "./placeholder-page";
import { PLACEHOLDERS } from "./placeholders";

describe("PlaceholderPage", () => {
  it("states that Findings is not implemented and which phase delivers it", () => {
    const p = PLACEHOLDERS.findings;
    render(<PlaceholderPage {...p} />);
    expect(screen.getByRole("heading", { level: 1, name: "Findings" })).toBeInTheDocument();
    expect(screen.getByText("Findings are not available yet")).toBeInTheDocument();
    expect(screen.getByText(/not implemented yet/)).toBeInTheDocument();
    expect(screen.getByText("Planned for Phase 3")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("uses the roadmap phase for every placeholder", () => {
    expect(PLACEHOLDERS.repositories.phase).toBe(2);
    expect(PLACEHOLDERS.findings.phase).toBe(3);
    expect(PLACEHOLDERS.pipelines.phase).toBe(2);
  });
});
