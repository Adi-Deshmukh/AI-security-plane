import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { overview } from "@/components/dashboard/fixtures";
import { renderWithClient } from "@/test-utils";

import { RepositoriesView } from "./repositories-view";
import { fakeRepositoriesApi, sampleRepo } from "./test-api";

const { toastSuccess, toastError, toastInfo } = vi.hoisted(() => ({
  toastSuccess: vi.fn(),
  toastError: vi.fn(),
  toastInfo: vi.fn(),
}));

vi.mock("sonner", async (importOriginal) => ({
  ...(await importOriginal<typeof import("sonner")>()),
  toast: Object.assign(vi.fn(), {
    success: toastSuccess,
    error: toastError,
    info: toastInfo,
  }),
}));

describe("RepositoriesView", () => {
  beforeEach(() => {
    toastSuccess.mockClear();
    toastError.mockClear();
    toastInfo.mockClear();
  });

  it("shows unconfigured token guidance and disables Validate token", async () => {
    fakeRepositoriesApi({ settings: overview() });
    renderWithClient(<RepositoriesView />);
    await screen.findByText(/No GitHub personal access token is configured yet/);
    expect(screen.getByRole("button", { name: "Validate token" })).toBeDisabled();
  });

  it("validates configured GitHub token and displays invalid token error cleanly", async () => {
    fakeRepositoriesApi();
    renderWithClient(<RepositoriesView />);
    const validateBtn = await screen.findByRole("button", { name: "Validate token" });
    await waitFor(() => expect(validateBtn).toBeEnabled());
    await userEvent.click(validateBtn);

    const summary = await screen.findByTestId("github-validation-result");
    expect(within(summary).getByText("Valid")).toBeInTheDocument();
    expect(within(summary).getByText("@octocat")).toBeInTheDocument();
    expect(within(summary).getByText("Fine-grained PAT")).toBeInTheDocument();

    fakeRepositoriesApi({
      validationResult: {
        configured: true,
        decryptable: true,
        valid: false,
        status: "invalid",
        scopes: [],
        detail: "GitHub rejected the configured token.",
      },
    });
    renderWithClient(<RepositoriesView />);
    const secondBtn = screen.getAllByRole("button", { name: "Validate token" })[1];
    await waitFor(() => expect(secondBtn).toBeEnabled());
    await userEvent.click(secondBtn);
    expect(await screen.findByText("GitHub rejected the configured token.")).toBeInTheDocument();
  });

  it("discovers, searches, adds, syncs and removes repositories", async () => {
    const api = fakeRepositoriesApi();
    renderWithClient(<RepositoriesView />);

    await screen.findByText("acme/payments-api");
    expect(screen.getByText("acme/docs-portal")).toBeInTheDocument();

    // Search accessible GitHub repositories
    await userEvent.type(screen.getByLabelText("Accessible GitHub repositories"), "payments");
    await waitFor(() => expect(screen.queryByText("acme/docs-portal")).toBeNull());

    // Add acme/payments-api from discovery list
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Added acme/payments-api."));

    const row = await screen.findByTestId("repository-row-01970000-0000-7000-8000-000000001001");
    expect(within(row).getByText("main")).toBeInTheDocument();
    expect(within(row).getByText("a1b2c3d")).toBeInTheDocument();
    expect(within(row).getByText("fix: harden payment webhook")).toBeInTheDocument();
    expect(within(row).getByText("Not scanned")).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: /Run scan/ })).toBeEnabled();

    // Sync updates default branch
    await userEvent.click(within(row).getByRole("button", { name: "Sync" }));
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Synced acme/payments-api."));
    expect(await within(row).findByText("trunk")).toBeInTheDocument();

    // Remove repository with confirmation
    await userEvent.click(within(row).getByRole("button", { name: "Remove" }));
    const dialog = await screen.findByRole("alertdialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove repository" }));
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Removed acme/payments-api."));
    expect(api.getRepos()).toHaveLength(0);
  });

  it("rejects arbitrary clone URLs client-side without calling the API", async () => {
    const api = fakeRepositoriesApi({ initialRepos: [sampleRepo()] });
    renderWithClient(<RepositoriesView />);

    await userEvent.click(screen.getByRole("button", { name: "Add repositories" }));
    const input = await screen.findByLabelText("Import by repository name or GitHub HTTPS URL");
    await userEvent.type(input, "http://evil.example/acme/payments-api.git");
    await userEvent.click(screen.getByRole("button", { name: "Import repository" }));

    expect(await screen.findByText("Clone URL must use https.")).toBeInTheDocument();
    expect(api.calls.some((c) => c.method === "POST" && c.path === "/api/v1/repositories")).toBe(
      false,
    );
  });

  it("never shows a scan without AI analysis as a clean completion (quick task 261209-0o7)", async () => {
    fakeRepositoriesApi({
      initialRepos: [
        sampleRepo({
          id: "repo-ai-none",
          full_name: "acme/no-ai",
          last_scan_status: "completed",
          last_scan_ai_status: "not_configured",
        }),
        sampleRepo({
          id: "repo-ai-ran",
          provider_repo_id: 1003,
          name: "with-ai",
          full_name: "acme/with-ai",
          last_scan_status: "completed",
          last_scan_ai_status: "ran",
        }),
      ],
    });
    renderWithClient(<RepositoriesView />);
    await screen.findByText("acme/no-ai");
    expect(screen.getAllByText("Completed with errors")).toHaveLength(1);
    expect(screen.getAllByText("Completed")).toHaveLength(1);
  });

  it("searches connected repositories", async () => {
    fakeRepositoriesApi({
      initialRepos: [
        sampleRepo({ id: "repo-1", full_name: "acme/payments-api" }),
        sampleRepo({
          id: "repo-2",
          provider_repo_id: 1002,
          name: "docs-portal",
          full_name: "acme/docs-portal",
        }),
      ],
    });
    renderWithClient(<RepositoriesView />);

    await screen.findByText("acme/payments-api");
    expect(screen.getByText("acme/docs-portal")).toBeInTheDocument();

    await userEvent.type(screen.getByLabelText("Search connected repositories"), "docs");
    await waitFor(() => expect(screen.queryByText("acme/payments-api")).toBeNull());
    expect(screen.getByText("acme/docs-portal")).toBeInTheDocument();
  });

  it("triggers full and incremental scans, deduplicates active scans cleanly, and surfaces disabled reasons and 409s", async () => {
    const api = fakeRepositoriesApi({
      initialRepos: [
        sampleRepo({ id: "repo-ok", can_read: true, last_scan_status: "not_scanned" }),
        sampleRepo({
          id: "repo-noread",
          provider_repo_id: 1002,
          name: "locked-repo",
          full_name: "acme/locked-repo",
          can_read: false,
        }),
        sampleRepo({
          id: "repo-busy",
          provider_repo_id: 1003,
          name: "busy-repo",
          full_name: "acme/busy-repo",
          last_scan_status: "running",
        }),
      ],
    });
    renderWithClient(<RepositoriesView />);

    const okRow = await screen.findByTestId("repository-row-repo-ok");
    const lockedRow = screen.getByTestId("repository-row-repo-noread");
    const busyRow = screen.getByTestId("repository-row-repo-busy");

    expect(
      within(lockedRow).getByRole("button", {
        name: "Run scan (The configured token can't read this repository)",
      }),
    ).toBeDisabled();
    expect(
      within(busyRow).getByRole("button", { name: "Run scan (Scan in progress)" }),
    ).toBeDisabled();

    // Open menu -> Full scan & Incremental scan helper copy
    await userEvent.click(within(okRow).getByRole("button", { name: /Run scan/ }));
    expect(
      await screen.findByText(
        "Scans files changed since the last completed scan; runs a full scan if there is none",
      ),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("menuitem", { name: /Full scan/ }));

    await waitFor(() =>
      expect(toastSuccess).toHaveBeenCalledWith("Scan queued for acme/payments-api."),
    );
    const postCall = api.calls.find(
      (c) => c.method === "POST" && c.path === "/api/v1/repositories/repo-ok/scans",
    );
    expect(postCall).toBeDefined();
    expect(JSON.parse(postCall?.body ?? "{}")).toEqual({ mode: "full" });

    // Re-trigger with created=false -> info toast, not success
    fakeRepositoriesApi({
      initialRepos: [sampleRepo({ id: "repo-dup", can_read: true, last_scan_status: "completed" })],
      triggerCreated: false,
    });
    renderWithClient(<RepositoriesView />);
    const dupRow = await screen.findByTestId("repository-row-repo-dup");
    await userEvent.click(within(dupRow).getByRole("button", { name: /Run scan/ }));
    await userEvent.click(await screen.findByRole("menuitem", { name: /Incremental scan/ }));
    await waitFor(() =>
      expect(toastInfo).toHaveBeenCalledWith("A scan is already in progress for acme/payments-api."),
    );

    // 409 error -> toast.error with problem detail
    fakeRepositoriesApi({
      initialRepos: [sampleRepo({ id: "repo-409", can_read: true, last_scan_status: "not_scanned" })],
      triggerError: { status: 409, detail: "The configured token lacks read access." },
    });
    renderWithClient(<RepositoriesView />);
    const errRow = await screen.findByTestId("repository-row-repo-409");
    await userEvent.click(within(errRow).getByRole("button", { name: /Run scan/ }));
    await userEvent.click(await screen.findByRole("menuitem", { name: /Full scan/ }));
    await waitFor(() =>
      expect(toastError).toHaveBeenCalledWith("The configured token lacks read access."),
    );
  });
});
