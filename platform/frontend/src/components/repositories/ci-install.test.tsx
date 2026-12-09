import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithClient } from "@/test-utils";

import { RepositoriesView } from "./repositories-view";
import { RepositoryDetailView } from "./repository-detail-view";
import { fakeRepositoriesApi, sampleRepo } from "./test-api";

const { toastSuccess, toastError } = vi.hoisted(() => ({
  toastSuccess: vi.fn(),
  toastError: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/repositories",
  useSearchParams: () => new URLSearchParams(),
}));

vi.mock("sonner", async (importOriginal) => ({
  ...(await importOriginal<typeof import("sonner")>()),
  toast: Object.assign(vi.fn(), { success: toastSuccess, error: toastError, info: vi.fn() }),
}));

describe("GitHub Actions push scans (quick 261210-1uq)", () => {
  beforeEach(() => {
    toastSuccess.mockClear();
    toastError.mockClear();
  });

  it("explains the commit and secret, installs, and shows push scans as on", async () => {
    const repo = sampleRepo();
    const api = fakeRepositoriesApi({ initialRepos: [repo] });
    renderWithClient(<RepositoryDetailView repositoryId={repo.id} />);

    await screen.findByRole("heading", { level: 1, name: "acme/payments-api" });
    expect(screen.getByText("Push scans: not set up")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Set up push scans" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(".github/workflows/aiscp-security.yml")).toBeInTheDocument();
    expect(within(dialog).getByText("AISCP_TRIGGER_TOKEN")).toBeInTheDocument();
    expect(within(dialog).getByText(/does not\s+check out or run your code/)).toBeInTheDocument();

    await userEvent.click(within(dialog).getByRole("button", { name: "Set up push scans" }));

    await screen.findByText("Push scans: on");
    expect(screen.getByRole("button", { name: "Reinstall push scans" })).toBeInTheDocument();
    expect(toastSuccess).toHaveBeenCalledWith("Push scans are on for acme/payments-api.");
    const posts = api.calls.filter(
      (c) => c.method === "POST" && c.path === `/api/v1/repositories/${repo.id}/ci/install`,
    );
    expect(posts).toHaveLength(1);
  });

  it("reinstall says the token rotates", async () => {
    const repo = sampleRepo({ ci_status: "installed", ci_installed_at: "2026-12-10T09:00:00Z" });
    fakeRepositoriesApi({ initialRepos: [repo] });
    renderWithClient(<RepositoryDetailView repositoryId={repo.id} />);

    await screen.findByText("Push scans: on");
    await userEvent.click(screen.getByRole("button", { name: "Reinstall push scans" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(/Reinstalling rotates the token/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Reinstall" }));
    await waitFor(() =>
      expect(toastSuccess).toHaveBeenCalledWith(
        "Push scans are on for acme/payments-api. The trigger token was rotated.",
      ),
    );
  });

  it("shows the backend error in the dialog and the failed state with its code", async () => {
    const repo = sampleRepo();
    fakeRepositoriesApi({
      initialRepos: [repo],
      ciInstallError: {
        status: 403,
        detail: "The GitHub token cannot manage this repository's Actions secrets or workflows.",
        code: "github_permission_denied",
      },
    });
    renderWithClient(<RepositoryDetailView repositoryId={repo.id} />);

    await screen.findByRole("heading", { level: 1, name: "acme/payments-api" });
    await userEvent.click(screen.getByRole("button", { name: "Set up push scans" }));
    const dialog = await screen.findByRole("alertdialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Set up push scans" }));

    expect(
      await within(dialog).findByText(/cannot manage this repository's Actions secrets/),
    ).toBeInTheDocument();
    expect(await screen.findByText("Push scans: failed")).toBeInTheDocument();
    expect(screen.getByText("github_permission_denied")).toBeInTheDocument();
    expect(toastSuccess).not.toHaveBeenCalled();
  });

  it("shows the push-scan badge on each repository in the list", async () => {
    fakeRepositoriesApi({
      initialRepos: [
        sampleRepo({ ci_status: "installed" }),
        sampleRepo({
          id: "01970000-0000-7000-8000-000000000102",
          provider_repo_id: 1002,
          name: "web",
          full_name: "acme/web",
        }),
      ],
    });
    renderWithClient(<RepositoriesView />);

    expect(await screen.findByText("Push scans: on")).toBeInTheDocument();
    expect(screen.getByText("Push scans: not set up")).toBeInTheDocument();
  });
});
