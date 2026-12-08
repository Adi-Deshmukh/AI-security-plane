import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ConnectionStatusName } from "@/lib/api/repositories";
import { renderWithClient } from "@/test-utils";

import { RepositoriesView } from "./repositories-view";
import { RepositoryDetailView } from "./repository-detail-view";
import { fakeRepositoriesApi, sampleRepo } from "./test-api";

const { toastSuccess, toastError, toastWarning } = vi.hoisted(() => ({
  toastSuccess: vi.fn(),
  toastError: vi.fn(),
  toastWarning: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn() }),
}));

vi.mock("sonner", async (importOriginal) => ({
  ...(await importOriginal<typeof import("sonner")>()),
  toast: Object.assign(vi.fn(), { success: toastSuccess, error: toastError, warning: toastWarning }),
}));

const UNHEALTHY: Array<[ConnectionStatusName, RegExp]> = [
  ["token_missing", /no GitHub token is configured/],
  ["token_invalid", /GitHub rejected the token \(invalid or expired\)/],
  ["access_denied", /GitHub denied access/],
  ["not_found", /not found on GitHub/],
  ["error", /stored GitHub token could not be used/],
];

async function syncFromDetail() {
  const repo = sampleRepo();
  renderWithClient(<RepositoryDetailView repositoryId={repo.id} />);
  await screen.findByRole("heading", { level: 1, name: "acme/payments-api" });
  await userEvent.click(screen.getByRole("button", { name: /Sync metadata/ }));
}

describe("sync result toasts (WR-10: never report success for a recorded failure)", () => {
  beforeEach(() => {
    toastSuccess.mockClear();
    toastError.mockClear();
    toastWarning.mockClear();
  });

  it("shows success only when the repository is connected", async () => {
    fakeRepositoriesApi({ initialRepos: [sampleRepo()] });
    await syncFromDetail();
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Synced acme/payments-api."));
    expect(toastError).not.toHaveBeenCalled();
  });

  it.each(UNHEALTHY)("names the recorded status %s in plain words", async (status, message) => {
    fakeRepositoriesApi({ initialRepos: [sampleRepo()], syncResult: { connection_status: status } });
    await syncFromDetail();
    await waitFor(() => expect(toastError).toHaveBeenCalledTimes(1));
    expect(toastError.mock.calls[0]?.[0]).toMatch(/^Sync of acme\/payments-api did not succeed: /);
    expect(toastError.mock.calls[0]?.[0]).toMatch(message);
    expect(toastSuccess).not.toHaveBeenCalled();
  });

  it("reports GitHub rate limiting as rate limited, not as a success", async () => {
    fakeRepositoriesApi({
      initialRepos: [sampleRepo()],
      syncError: { status: 429, detail: "GitHub API rate limit exceeded. Try again later." },
    });
    await syncFromDetail();
    await waitFor(() => expect(toastError).toHaveBeenCalledTimes(1));
    expect(toastError.mock.calls[0]?.[0]).toMatch(/rate limit/i);
    expect(toastSuccess).not.toHaveBeenCalled();
  });

  it("uses the same honest toast from the repositories list", async () => {
    fakeRepositoriesApi({
      initialRepos: [sampleRepo()],
      syncResult: { connection_status: "token_invalid" },
    });
    renderWithClient(<RepositoriesView />);
    const row = await screen.findByTestId(`repository-row-${sampleRepo().id}`);
    await userEvent.click(within(row).getByRole("button", { name: "Sync" }));
    await waitFor(() => expect(toastError).toHaveBeenCalled());
    expect(toastError.mock.calls.at(-1)?.[0]).toMatch(/GitHub rejected the token/);
    expect(toastSuccess).not.toHaveBeenCalledWith("Synced acme/payments-api.");
  });
});
