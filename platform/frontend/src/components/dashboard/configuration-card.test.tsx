import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { jsonResponse, problemResponse, renderWithClient } from "@/test-utils";

import { ConfigurationCard } from "./configuration-card";
import { CONFIGURED_OK, overview } from "./fixtures";

function stubSettings(...responses: Array<() => Response>) {
  let call = 0;
  const fetchMock = vi.fn((input: Request) => {
    const path = new URL(input.url).pathname;
    if (path !== "/api/v1/settings") return Promise.reject(new Error(`unexpected ${path}`));
    const make = responses[Math.min(call, responses.length - 1)];
    call += 1;
    return Promise.resolve(make());
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function row(label: string) {
  return screen.getByText(label).closest("[data-config-row]") as HTMLElement;
}

describe("ConfigurationCard", () => {
  it("shows real status per row: GitHub configured, AI not configured, scanning defaults", async () => {
    stubSettings(() =>
      jsonResponse(overview({ github: { kind: "github_pat", ...CONFIGURED_OK } })),
    );
    renderWithClient(<ConfigurationCard />);

    await screen.findByText("GitHub token");
    expect(within(row("GitHub token")).getByText("Configured")).toBeInTheDocument();
    expect(within(row("AI provider")).getByText("Not configured")).toBeInTheDocument();
    expect(within(row("Scanning preferences")).getByText("Using defaults")).toBeInTheDocument();
    // Amendment 2: the scanning row never says "Not configured".
    expect(within(row("Scanning preferences")).queryByText("Not configured")).toBeNull();

    const configureAi = screen.getByRole("link", { name: "Configure AI" });
    expect(configureAi).toHaveAttribute("href", "/settings#ai");
    expect(screen.getByRole("link", { name: "Configure GitHub" })).toHaveAttribute(
      "href",
      "/settings#github",
    );
    expect(screen.getByRole("link", { name: "Configure scanning" })).toHaveAttribute(
      "href",
      "/settings#scanning",
    );
  });

  it("shows Re-enter required when the GitHub token is undecryptable", async () => {
    stubSettings(() =>
      jsonResponse(
        overview({
          github: { kind: "github_pat", configured: true, status: "undecryptable", updated_at: null },
        }),
      ),
    );
    renderWithClient(<ConfigurationCard />);
    await screen.findByText("Re-enter required");
    expect(within(row("GitHub token")).getByText("Re-enter required")).toBeInTheDocument();
  });

  it("shows provider and model (mono) and Customized when configured", async () => {
    stubSettings(() =>
      jsonResponse(
        overview({
          ai_api_key: { kind: "ai_api_key", ...CONFIGURED_OK },
          ai_provider: {
            provider: "anthropic",
            model: "claude-test-model",
            base_url: null,
            updated_at: "2026-12-08T10:00:00Z",
          },
          scanning: { ...overview().scanning, customized: true },
        }),
      ),
    );
    renderWithClient(<ConfigurationCard />);
    await screen.findByText("claude-test-model", { exact: false });
    expect(within(row("AI provider")).getByText("Configured")).toBeInTheDocument();
    expect(screen.getByText("Anthropic · claude-test-model")).toHaveClass("font-mono");
    expect(within(row("Scanning preferences")).getByText("Customized")).toBeInTheDocument();
  });

  it("renders skeletons while loading", () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(() => {})));
    renderWithClient(<ConfigurationCard />);
    expect(screen.getAllByTestId("config-row-skeleton")).toHaveLength(3);
  });

  it("renders an inline error with Retry loading that refetches", async () => {
    const fetchMock = stubSettings(
      () => problemResponse(500, { request_id: "req-123" }),
      () => jsonResponse(overview()),
    );
    renderWithClient(<ConfigurationCard />);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn't load settings.");
    expect(alert).toHaveTextContent("req-123");
    await userEvent.click(screen.getByRole("button", { name: "Retry loading" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    expect(await screen.findByText("GitHub token")).toBeInTheDocument();
  });
});
