import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { VerdictChip } from "./verdict-chip";

describe("VerdictChip", () => {
  it("renders each verdict as visible text, never colour alone", () => {
    const { rerender } = render(<VerdictChip verdict="PASSED" />);
    expect(screen.getByText("Passed")).toBeInTheDocument();

    rerender(<VerdictChip verdict="FAILED" />);
    expect(screen.getByText("Failed")).toBeInTheDocument();

    rerender(<VerdictChip verdict="NOT_APPLICABLE" />);
    expect(screen.getByText("Not applicable")).toBeInTheDocument();
  });
});
