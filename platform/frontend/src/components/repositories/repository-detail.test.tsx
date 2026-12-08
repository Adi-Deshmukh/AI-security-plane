import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithClient } from "@/test-utils";

import { RepositoryDetailView } from "./repository-detail-view";
import { fakeRepositoriesApi, sampleRepo } from "./test-api";

const replace = vi.fn();
const { toastSuccess } = vi.hoisted(() => ({ toastSuccess: vi.fn() }));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace }),
}));

vi.mock("sonner", async (importOriginal) => ({
  ...(await importOriginal<typeof import("sonner")>()),
  toast: Object.assign(vi.fn(), { success: toastSuccess, error: vi.fn() }),
}));

describe("RepositoryDetailView", () => {
  beforeEach(() => {
    replace.mockReset();
    toastSuccess.mockClear();
  });

  it("displays full stored metadata, last commit, last scan status and disabled Run scan button", async () => {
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
    expect(screen.getByRole("button", { name: /Run scan/ })).toBeDisabled();

    await userEvent.click(screen.getByRole("button", { name: "Remove" }));
    const dialog = await screen.findByRole("alertdialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove repository" }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/repositories"));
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
