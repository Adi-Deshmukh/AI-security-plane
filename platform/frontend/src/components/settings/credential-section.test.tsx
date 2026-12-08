import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CONFIGURED_OK, overview } from "@/components/dashboard/fixtures";
import { renderWithClient } from "@/test-utils";

import { SettingsView } from "./settings-view";
import { fakeSettingsApi } from "./test-api";

const { toastSuccess } = vi.hoisted(() => ({ toastSuccess: vi.fn() }));
vi.mock("sonner", async (importOriginal) => ({
  ...(await importOriginal<typeof import("sonner")>()),
  toast: Object.assign(vi.fn(), { success: toastSuccess, error: vi.fn() }),
}));

const CANARY = "ghp_CANARY_credential_section_0123456789";

async function githubCard() {
  return within(await screen.findByRole("region", { name: "GitHub" }));
}

describe("CredentialSection (GitHub)", () => {
  beforeEach(() => toastSuccess.mockClear());

  it("unconfigured: empty password input and a Save token button, no Remove", async () => {
    fakeSettingsApi();
    renderWithClient(<SettingsView />);
    const card = await githubCard();
    const input = card.getByLabelText("Personal access token");
    expect(input).toHaveAttribute("type", "password");
    expect(input).toHaveAttribute("autocomplete", "off");
    expect(input).toHaveAttribute("spellcheck", "false");
    expect(input).toHaveValue("");
    expect(input).toHaveAttribute("placeholder", "Paste your token");
    expect(card.getByText("Not configured")).toBeInTheDocument();
    expect(card.getByRole("button", { name: "Save token" })).toBeInTheDocument();
    expect(card.queryByRole("button", { name: "Remove" })).toBeNull();
  });

  it("configured: Replace token and Remove, input still empty with no value attribute", async () => {
    fakeSettingsApi(overview({ github: { kind: "github_pat", ...CONFIGURED_OK } }));
    renderWithClient(<SettingsView />);
    const card = await githubCard();
    const input = card.getByLabelText("Personal access token");
    expect(input).toHaveValue("");
    expect(input).not.toHaveAttribute("value");
    expect(input).toHaveAttribute("placeholder", "Leave blank to keep the current token");
    expect(card.getByText("Configured")).toBeInTheDocument();
    expect(card.getByText(/^Last updated/)).toBeInTheDocument();
    expect(card.getByRole("button", { name: "Replace token" })).toBeInTheDocument();
    expect(card.getByRole("button", { name: "Remove" })).toBeInTheDocument();
  });

  it("blank submit sends nothing and shows no success toast", async () => {
    const api = fakeSettingsApi();
    renderWithClient(<SettingsView />);
    const card = await githubCard();
    await userEvent.type(card.getByLabelText("Personal access token"), "   ");
    await userEvent.click(card.getByRole("button", { name: "Save token" }));
    expect(api.writes()).toEqual([]);
    expect(toastSuccess).not.toHaveBeenCalled();
    expect(card.getByText("Paste a token to save it.")).toBeInTheDocument();
  });

  it("saving sends one PUT, clears the input, toasts and flips to Replace token", async () => {
    const api = fakeSettingsApi();
    renderWithClient(<SettingsView />);
    const card = await githubCard();
    const input = card.getByLabelText("Personal access token");
    await userEvent.type(input, CANARY);
    await userEvent.click(card.getByRole("button", { name: "Save token" }));

    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("GitHub token saved."));
    expect(api.writes()).toEqual([
      { method: "PUT", path: "/api/v1/settings/credentials/github_pat", body: JSON.stringify({ value: CANARY }) },
    ]);
    expect(input).toHaveValue("");
    expect(await card.findByRole("button", { name: "Replace token" })).toBeInTheDocument();
    expect(card.getByText("Configured")).toBeInTheDocument();
    expect(document.body.innerHTML).not.toContain(CANARY);
  });

  it("replacing a configured token toasts the Amendment 1 copy", async () => {
    fakeSettingsApi(overview({ github: { kind: "github_pat", ...CONFIGURED_OK } }));
    renderWithClient(<SettingsView />);
    const card = await githubCard();
    await userEvent.type(card.getByLabelText("Personal access token"), CANARY);
    await userEvent.click(card.getByRole("button", { name: "Replace token" }));
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("GitHub token replaced."));
  });

  it("Remove asks for confirmation; Cancel sends nothing, Remove token sends DELETE", async () => {
    const api = fakeSettingsApi(overview({ github: { kind: "github_pat", ...CONFIGURED_OK } }));
    renderWithClient(<SettingsView />);
    const card = await githubCard();

    await userEvent.click(card.getByRole("button", { name: "Remove" }));
    let dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText("Remove GitHub token?")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(api.writes()).toEqual([]);

    await userEvent.click(card.getByRole("button", { name: "Remove" }));
    dialog = await screen.findByRole("alertdialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove token" }));
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("GitHub token removed."));
    expect(api.writes()).toEqual([
      { method: "DELETE", path: "/api/v1/settings/credentials/github_pat", body: "" },
    ]);
    expect(await card.findByRole("button", { name: "Save token" })).toBeInTheDocument();
  });

  it("undecryptable renders the re-enter state, not an error page", async () => {
    fakeSettingsApi(
      overview({ github: { kind: "github_pat", configured: true, status: "undecryptable", updated_at: null } }),
    );
    renderWithClient(<SettingsView />);
    const card = await githubCard();
    expect(card.getByText("Re-enter required")).toBeInTheDocument();
    expect(
      card.getByText(
        "This token can't be decrypted with the current encryption keys. Paste it again to restore it.",
      ),
    ).toBeInTheDocument();
    expect(card.getByLabelText("Personal access token")).toHaveAttribute(
      "placeholder",
      "Paste the token again",
    );
    expect(card.getByRole("button", { name: "Replace token" })).toBeInTheDocument();
    expect(card.queryByRole("button", { name: "Test connection" })).toBeNull();
  });

  it("configured GitHub token offers Test connection and shows validation output", async () => {
    fakeSettingsApi(overview({ github: { kind: "github_pat", ...CONFIGURED_OK } }), {
      "POST /api/v1/repositories/github/validate": () =>
        new Response(
          JSON.stringify({
            configured: true,
            decryptable: true,
            valid: true,
            status: "valid",
            login: "octocat",
            token_type: "fine_grained",
            expires_at: null,
            scopes: [],
            detail: null,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
    });
    renderWithClient(<SettingsView />);
    const card = await githubCard();
    await userEvent.click(card.getByRole("button", { name: "Test connection" }));
    expect(await card.findByText("@octocat")).toBeInTheDocument();
    expect(card.getByText("Fine-grained PAT")).toBeInTheDocument();
  });
});
