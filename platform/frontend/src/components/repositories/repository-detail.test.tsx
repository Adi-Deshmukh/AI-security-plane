import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithClient } from "@/test-utils";

import { RepositoryDetailView } from "./repository-detail-view";
import { fakeRepositoriesApi, sampleRepo, sampleScan } from "./test-api";

const replace = vi.fn();
const { toastSuccess, toastError, toastInfo } = vi.hoisted(() => ({
  toastSuccess: vi.fn(),
  toastError: vi.fn(),
  toastInfo: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace }),
}));

vi.mock("sonner", async (importOriginal) => ({
  ...(await importOriginal<typeof import("sonner")>()),
  toast: Object.assign(vi.fn(), {
    success: toastSuccess,
    error: toastError,
    info: toastInfo,
  }),
}));

describe("RepositoryDetailView", () => {
  beforeEach(() => {
    replace.mockReset();
    toastSuccess.mockClear();
    toastError.mockClear();
    toastInfo.mockClear();
  });

  it("displays full stored metadata, last commit, last scan status and enabled Run scan button", async () => {
    const repo = sampleRepo();
    fakeRepositoriesApi({ initialRepos: [repo] });
    renderWithClient(<RepositoryDetailView repositoryId={repo.id} />);

    await screen.findByRole("heading", { level: 1, name: "acme/payments-api" });
    expect(screen.getByText(repo.id)).toBeInTheDocument();
    expect(screen.getByText("1001")).toBeInTheDocument();
    expect(screen.getByText("https://github.com/acme/payments-api.git")).toBeInTheDocument();
    expect(screen.getByText("main")).toBeInTheDocument();
    expect(screen.getByText("a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2")).toBeInTheDocument();
    expect(screen.getByText("fix: harden payment webhook")).toBeInTheDocument();
    expect(screen.getAllByText("Not scanned").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByRole("button", { name: /Run scan/ })).toBeEnabled();
    expect(screen.getByText("No scans yet")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Remove" }));
    const dialog = await screen.findByRole("alertdialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove repository" }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/repositories"));
  });

  it("shows Cancel scan in header for an active scan and updates to Cancelled after 200", async () => {
    const repo = sampleRepo({ last_scan_status: "pending" });
    const scan = sampleScan({
      id: "scan-active-1",
      repository_id: repo.id,
      status: "pending",
      counts: null,
      finished_at: null,
    });
    fakeRepositoriesApi({ initialRepos: [repo], initialScans: [scan], cancelStatus: 200 });
    renderWithClient(<RepositoryDetailView repositoryId={repo.id} />);

    await screen.findByRole("heading", { level: 1, name: "acme/payments-api" });
    const cancelButtons = await screen.findAllByRole("button", { name: "Cancel scan" });
    expect(cancelButtons.length).toBeGreaterThanOrEqual(1);

    await userEvent.click(cancelButtons[0]);
    const dialog = await screen.findByRole("alertdialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Confirm cancel" }));

    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Scan cancelled."));
    expect(await screen.findAllByText("Cancelled")).not.toHaveLength(0);
    expect(screen.queryByRole("button", { name: "Cancel scan" })).toBeNull();
  });

  it("explains an unknown token write capability instead of claiming write access (WR-01)", async () => {
    const repo = sampleRepo({ can_write: null });
    fakeRepositoriesApi({ initialRepos: [repo] });
    renderWithClient(<RepositoryDetailView repositoryId={repo.id} />);

    await screen.findByRole("heading", { level: 1, name: "acme/payments-api" });
    expect(screen.getByText("Write: unknown")).toBeInTheDocument();
    expect(screen.getByText(/verified when a PR is opened \(Phase 5\)/)).toBeInTheDocument();
    expect(screen.queryByText("Write (PR)")).not.toBeInTheDocument();
  });
});
