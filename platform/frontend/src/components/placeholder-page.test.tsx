import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { PlaceholderPage } from "./placeholder-page";
import { PLACEHOLDERS } from "./placeholders";

describe("PlaceholderPage", () => {
  it("states that Pipelines is not implemented and which phase delivers it", () => {
    const p = PLACEHOLDERS.pipelines;
    render(<PlaceholderPage {...p} />);
    expect(screen.getByRole("heading", { level: 1, name: "Pipelines" })).toBeInTheDocument();
    expect(screen.getByText("Pipelines are not available yet")).toBeInTheDocument();
    expect(screen.getByText(/not implemented yet/)).toBeInTheDocument();
    expect(screen.getByText("Planned for Phase 2")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("uses the roadmap phase for remaining placeholders", () => {
    expect(PLACEHOLDERS.pipelines.phase).toBe(2);
    expect("findings" in PLACEHOLDERS).toBe(false);
  });
});
