import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { overview } from "@/components/dashboard/fixtures";
import { renderWithClient } from "@/test-utils";

import { RepositoriesView } from "./repositories-view";
import { fakeRepositoriesApi, sampleRepo } from "./test-api";

const { toastSuccess, toastError } = vi.hoisted(() => ({
  toastSuccess: vi.fn(),
  toastError: vi.fn(),
}));

vi.mock("sonner", async (importOriginal) => ({
  ...(await importOriginal<typeof import("sonner")>()),
  toast: Object.assign(vi.fn(), { success: toastSuccess, error: toastError }),
}));

describe("RepositoriesView", () => {
  beforeEach(() => {
    toastSuccess.mockClear();
    toastError.mockClear();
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
    expect(within(row).getByRole("button", { name: /Run scan/ })).toBeDisabled();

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
});
