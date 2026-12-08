import { screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { jsonResponse, renderWithClient } from "@/test-utils";

import { HealthCard } from "./health-card";

function routeFetch(handlers: { live: () => Response | Promise<Response>; ready: () => Response | Promise<Response> }) {
  return vi.fn((input: Request) => {
    const path = new URL(input.url).pathname;
    if (path === "/api/v1/health/live") return Promise.resolve(handlers.live());
    if (path === "/api/v1/health/ready") return Promise.resolve(handlers.ready());
    return Promise.reject(new Error(`unexpected ${path}`));
  });
}

const READY_OK = { status: "ready", checks: { database: "ok", migrations: "ok" } };

describe("HealthCard", () => {
  it("shows Live and Ready when both checks pass", async () => {
    vi.stubGlobal(
      "fetch",
      routeFetch({ live: () => jsonResponse({ status: "ok" }), ready: () => jsonResponse(READY_OK) }),
    );
    renderWithClient(<HealthCard />);
    expect(await screen.findByText("Live")).toBeInTheDocument();
    expect(await screen.findByText("Ready")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("renders a 503 from /ready as Not ready with guidance, not as a crash", async () => {
    vi.stubGlobal(
      "fetch",
      routeFetch({
        live: () => jsonResponse({ status: "ok" }),
        ready: () =>
          jsonResponse({ status: "not_ready", checks: { database: "ok", migrations: "pending" } }, 503),
      }),
    );
    renderWithClient(<HealthCard />);
    expect(await screen.findByText("Not ready")).toBeInTheDocument();
    expect(screen.getByText("Live")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent(
      "The database is unreachable or migrations are pending. Run alembic upgrade head and select Refresh health.",
    );
  });

  it("shows Unreachable with the start-the-backend copy when the API cannot be reached", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    renderWithClient(<HealthCard />);
    expect(await screen.findByText("Unreachable")).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent(
        "The API isn't responding. Start the backend (127.0.0.1:8000) and select Refresh health.",
      ),
    );
  });

  it("has a Refresh health button that refetches", async () => {
    const fetchMock = routeFetch({
      live: () => jsonResponse({ status: "ok" }),
      ready: () => jsonResponse(READY_OK),
    });
    vi.stubGlobal("fetch", fetchMock);
    renderWithClient(<HealthCard />);
    await screen.findByText("Ready");
    const before = fetchMock.mock.calls.length;
    screen.getByRole("button", { name: "Refresh health" }).click();
    await waitFor(() => expect(fetchMock.mock.calls.length).toBeGreaterThan(before));
  });
});
