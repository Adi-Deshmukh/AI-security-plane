import { screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { jsonResponse, problemResponse, renderWithClient } from "@/test-utils";

import { FindingsCard } from "./findings-card";

describe("FindingsCard", () => {
  it("renders severity breakdown links when open findings exist", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse({
          open_by_severity: { critical: 2, high: 4, medium: 1, low: 0, info: 0 },
          by_status: { open: 7 },
          repositories_with_open: 2,
        }),
      ),
    );

    renderWithClient(<FindingsCard />);
    expect(await screen.findByText("7 open")).toBeInTheDocument();
    expect(screen.getByText("2 repositories with open findings")).toBeInTheDocument();

    const criticalLink = screen.getByRole("link", { name: /Critical/ });
    expect(criticalLink).toHaveAttribute(
      "href",
      "/findings?severity=critical&status=open&status=reopened",
    );
    expect(criticalLink).toHaveTextContent("2");
  });

  it("renders honest zero state when no open findings exist", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse({
          open_by_severity: { critical: 0, high: 0, medium: 0, low: 0, info: 0 },
          by_status: {},
          repositories_with_open: 0,
        }),
      ),
    );

    const { container } = renderWithClient(<FindingsCard />);
    expect(await screen.findByRole("heading", { level: 3, name: "No open findings" })).toBeInTheDocument();
    expect(screen.getByText("Run a scan from Repositories.")).toBeInTheDocument();
    expect(container.querySelector("svg[class*='recharts'], canvas")).toBeNull();
  });

  it("renders QueryError when summary fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => problemResponse(500, { detail: "boom" })),
    );

    renderWithClient(<FindingsCard />);
    await waitFor(() =>
      expect(
        screen.getByText(
          "Couldn't load findings summary. Retry, or check that the backend is running.",
        ),
      ).toBeInTheDocument(),
    );
  });
});
