import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ProductDemo } from "./product-demo";

describe("ProductDemo", () => {
  it("starts as an unscanned example repository with the default file open", () => {
    render(<ProductDemo />);

    expect(screen.getByText("Demonstration data — not a live scan")).toBeInTheDocument();
    expect(screen.getByText(/authenticate_user/)).toBeInTheDocument();
    expect(screen.getByText(/No scan yet in this demonstration/)).toBeInTheDocument();
  });

  it("has no autoplay transport and never advances on its own", () => {
    vi.useFakeTimers();
    try {
      render(<ProductDemo />);
      expect(screen.queryByRole("button", { name: /play|pause|replay/i })).not.toBeInTheDocument();
      act(() => {
        vi.advanceTimersByTime(60_000);
      });
      expect(screen.getByText(/No scan yet in this demonstration/)).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it("steps through stages with Back and Next when not pinned", async () => {
    const user = userEvent.setup();
    render(<ProductDemo />);

    const back = screen.getByRole("button", { name: "Previous stage" });
    const next = screen.getByRole("button", { name: "Next stage" });
    expect(back).toBeDisabled();

    await user.click(next);
    await user.click(next);
    expect(screen.getByRole("button", { name: /Finding appears/ })).toHaveAttribute(
      "aria-current",
      "step",
    );
    expect(screen.getByText("SQL injection in login query")).toBeInTheDocument();

    await user.click(back);
    expect(screen.getByRole("button", { name: /Scanner highlights/ })).toHaveAttribute(
      "aria-current",
      "step",
    );

    await user.click(screen.getByRole("button", { name: /Pull request preview/ }));
    expect(next).toBeDisabled();
  });

  it("selecting another file shows its code and findings", async () => {
    const user = userEvent.setup();
    render(<ProductDemo />);

    await user.click(screen.getByRole("button", { name: /permissions\.py/ }));

    expect(screen.getByText(/require_admin/)).toBeInTheDocument();
    expect(
      screen.getByText("Authorization checked after privileged handler runs"),
    ).toBeInTheDocument();
  });

  it("walks proposal, diff, and validation when stages are selected", async () => {
    const user = userEvent.setup();
    render(<ProductDemo />);

    await user.click(screen.getByRole("button", { name: /AI proposal/ }));
    expect(screen.getByText(/Bind the username as a query parameter/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Validation checks/ }));
    expect(screen.getAllByText("Passed")).toHaveLength(2);
    expect(screen.getByText("Not applicable")).toBeInTheDocument();
    expect(
      screen.getByText(/No tests were run by this check — not reported as a pass/),
    ).toBeInTheDocument();
  });

  it("blocks acceptance in the demonstration when a check stands Failed", async () => {
    const user = userEvent.setup();
    render(<ProductDemo />);

    await user.click(screen.getByRole("button", { name: /permissions\.py/ }));
    await user.click(screen.getByRole("button", { name: /Human review/ }));

    expect(screen.getByText(/Publishing is blocked while a check stands Failed/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Accept fix" })).toBeDisabled();
  });
});
