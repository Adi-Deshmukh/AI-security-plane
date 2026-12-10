import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import ArchitecturePage from "./page";

describe("ArchitecturePage", () => {
  it("explains deterministic orchestration and the human merge gate", () => {
    render(<ArchitecturePage />);

    expect(
      screen.getByRole("heading", { level: 1, name: /One control plane\. Deterministic by design/ }),
    ).toBeInTheDocument();
    expect(screen.getByText("The model proposes; the platform decides")).toBeInTheDocument();
    expect(screen.getByText(/verifies the head SHA/)).toBeInTheDocument();
    // The only call to action routes to the existing login page.
    const ctas = screen.getAllByRole("link", { name: /get started/i });
    expect(ctas.length).toBeGreaterThan(0);
    for (const cta of ctas) expect(cta).toHaveAttribute("href", "/login");
  });
});
