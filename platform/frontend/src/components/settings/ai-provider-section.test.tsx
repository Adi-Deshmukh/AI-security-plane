import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CONFIGURED_OK, overview } from "@/components/dashboard/fixtures";
import { problemResponse, renderWithClient } from "@/test-utils";

import { SettingsView } from "./settings-view";
import { fakeSettingsApi } from "./test-api";

const { toastSuccess } = vi.hoisted(() => ({ toastSuccess: vi.fn() }));
vi.mock("sonner", async (importOriginal) => ({
  ...(await importOriginal<typeof import("sonner")>()),
  toast: Object.assign(vi.fn(), { success: toastSuccess, error: vi.fn() }),
}));

const KEY_CANARY = "sk-CANARY_ai_section_abcdef0123456789";
const COMPATIBLE = overview({
  ai_provider: {
    provider: "openai_compatible",
    model: "llama3.1",
    base_url: "https://llm.example.test/v1",
    updated_at: "2026-12-08T10:00:00Z",
  },
});

async function aiCard() {
  return within(await screen.findByRole("region", { name: "AI provider" }));
}

describe("AIProviderSection", () => {
  beforeEach(() => toastSuccess.mockClear());

  it("offers the four providers and shows Base URL only for OpenAI-compatible", async () => {
    fakeSettingsApi();
    renderWithClient(<SettingsView />);
    const card = await aiCard();
    expect(card.queryByLabelText("Base URL")).toBeNull();

    await userEvent.click(card.getByRole("combobox", { name: "Provider" }));
    const options = (await screen.findAllByRole("option")).map((o) => o.textContent);
    expect(options).toEqual([
      "OpenAI",
      "Anthropic",
      "Google Gemini",
      "OpenAI-compatible (Ollama, others)",
    ]);
    await userEvent.click(screen.getByRole("option", { name: "OpenAI-compatible (Ollama, others)" }));
    const baseUrl = await card.findByLabelText("Base URL");
    expect(baseUrl).toHaveClass("font-mono");
    expect(card.getByText("Must use https, or http on localhost / 127.0.0.1.")).toBeInTheDocument();
  });

  it("validates model and base URL client-side without sending a request", async () => {
    const api = fakeSettingsApi(COMPATIBLE);
    renderWithClient(<SettingsView />);
    const card = await aiCard();
    await userEvent.clear(card.getByLabelText("Model"));
    await userEvent.clear(card.getByLabelText("Base URL"));
    await userEvent.type(card.getByLabelText("Base URL"), "http://example.test");
    await userEvent.click(card.getByRole("button", { name: "Save AI settings" }));
    expect(card.getByText("Enter a model name.")).toBeInTheDocument();
    expect(card.getByText("Use an https URL, or http on localhost or 127.0.0.1.")).toBeInTheDocument();
    expect(card.getByLabelText("Model")).toHaveAttribute("aria-invalid", "true");
    expect(api.writes()).toEqual([]);
  });

  it("maps 422 problem errors to the matching field", async () => {
    fakeSettingsApi(COMPATIBLE, {
      "PUT /api/v1/settings/ai-provider": () =>
        problemResponse(422, { errors: [{ loc: ["body", "base_url"], msg: "Value error, must not contain credentials" }] }),
    });
    renderWithClient(<SettingsView />);
    const card = await aiCard();
    await userEvent.click(card.getByRole("button", { name: "Save AI settings" }));
    expect(await card.findByText("Value error, must not contain credentials")).toBeInTheDocument();
    expect(card.getByLabelText("Base URL")).toHaveAttribute("aria-invalid", "true");
    expect(toastSuccess).not.toHaveBeenCalled();
  });

  it("shows the partial-failure copy when the config saved but the key did not", async () => {
    fakeSettingsApi(overview(), {
      "PUT /api/v1/settings/ai-provider": () =>
        problemResponse(400, {
          detail: "AI settings saved, but the API key couldn't be saved.",
          config_saved: true,
          request_id: "req-partial-1",
        }),
    });
    renderWithClient(<SettingsView />);
    const card = await aiCard();
    await userEvent.type(card.getByLabelText("Model"), "gpt-test");
    const key = card.getByLabelText("API key");
    await userEvent.type(key, KEY_CANARY);
    await userEvent.click(card.getByRole("button", { name: "Save AI settings" }));
    const alert = await card.findByRole("alert");
    expect(alert).toHaveTextContent("AI settings saved, but the API key couldn't be saved.");
    expect(alert).toHaveTextContent("Try again.");
    expect(alert).toHaveTextContent("req-partial-1");
    expect(key).toHaveValue("");
    expect(toastSuccess).not.toHaveBeenCalled();
    expect(document.body.innerHTML).not.toContain(KEY_CANARY);
  });

  it("saves provider, model and key in one PUT, clears the key and toasts", async () => {
    const api = fakeSettingsApi();
    renderWithClient(<SettingsView />);
    const card = await aiCard();
    const model = card.getByLabelText("Model");
    expect(model).toHaveClass("font-mono");
    await userEvent.type(model, "gpt-test");
    const key = card.getByLabelText("API key");
    expect(key).toHaveAttribute("type", "password");
    expect(key).toHaveAttribute("autocomplete", "new-password");
    await userEvent.type(key, KEY_CANARY);
    await userEvent.click(card.getByRole("button", { name: "Save AI settings" }));

    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("AI settings saved. AI API key saved."));
    expect(api.writes()).toHaveLength(1);
    expect(JSON.parse(api.writes()[0].body)).toEqual({
      provider: "openai",
      model: "gpt-test",
      base_url: null,
      api_key: KEY_CANARY,
    });
    expect(key).toHaveValue("");
    expect(await card.findByText("Configured")).toBeInTheDocument();
  });

  it("a blank key keeps the stored key (api_key null) and says AI settings saved", async () => {
    const api = fakeSettingsApi(
      overview({ ai_api_key: { kind: "ai_api_key", ...CONFIGURED_OK }, ai_provider: COMPATIBLE.ai_provider }),
    );
    renderWithClient(<SettingsView />);
    const card = await aiCard();
    expect(card.getByLabelText("API key")).toHaveAttribute(
      "placeholder",
      "Leave blank to keep the current key",
    );
    await userEvent.click(card.getByRole("button", { name: "Save AI settings" }));
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("AI settings saved."));
    expect(JSON.parse(api.writes()[0].body).api_key).toBeNull();
  });

  it("rejects a base URL with a query string client-side (BE-WR-04)", async () => {
    const api = fakeSettingsApi(COMPATIBLE);
    renderWithClient(<SettingsView />);
    const card = await aiCard();
    await userEvent.clear(card.getByLabelText("Base URL"));
    await userEvent.type(card.getByLabelText("Base URL"), "https://llm.example.test/v1?key=abc");
    await userEvent.click(card.getByRole("button", { name: "Save AI settings" }));
    expect(
      card.getByText("Remove the query string. Put API keys in the API key field."),
    ).toBeInTheDocument();
    expect(api.writes()).toEqual([]);
  });

  it("warns before and reports after a destination change removes the stored key (BE-WR-03)", async () => {
    const api = fakeSettingsApi(
      overview({ ai_api_key: { kind: "ai_api_key", ...CONFIGURED_OK }, ai_provider: COMPATIBLE.ai_provider }),
    );
    renderWithClient(<SettingsView />);
    const card = await aiCard();
    const warning = "Changing the provider or base URL removes the stored API key unless you enter it again.";
    expect(card.queryByText(warning)).toBeNull();

    await userEvent.clear(card.getByLabelText("Base URL"));
    await userEvent.type(card.getByLabelText("Base URL"), "https://other.example.test/v1");
    expect(card.getByText(warning)).toBeInTheDocument();
    await userEvent.click(card.getByRole("button", { name: "Save AI settings" }));

    await waitFor(() =>
      expect(toastSuccess).toHaveBeenCalledWith(
        "AI settings saved. AI API key removed because the provider or base URL changed.",
      ),
    );
    expect(JSON.parse(api.writes()[0].body).api_key).toBeNull();
  });

  it("does not warn when a new key is entered with the destination change", async () => {
    fakeSettingsApi(
      overview({ ai_api_key: { kind: "ai_api_key", ...CONFIGURED_OK }, ai_provider: COMPATIBLE.ai_provider }),
    );
    renderWithClient(<SettingsView />);
    const card = await aiCard();
    await userEvent.clear(card.getByLabelText("Base URL"));
    await userEvent.type(card.getByLabelText("Base URL"), "https://other.example.test/v1");
    await userEvent.type(card.getByLabelText("API key"), KEY_CANARY);
    await userEvent.click(card.getByRole("button", { name: "Save AI settings" }));
    await waitFor(() =>
      expect(toastSuccess).toHaveBeenCalledWith("AI settings saved. AI API key replaced."),
    );
  });

  it("replacing a configured key toasts the replaced copy", async () => {
    fakeSettingsApi(
      overview({ ai_api_key: { kind: "ai_api_key", ...CONFIGURED_OK }, ai_provider: COMPATIBLE.ai_provider }),
    );
    renderWithClient(<SettingsView />);
    const card = await aiCard();
    await userEvent.type(card.getByLabelText("API key"), KEY_CANARY);
    await userEvent.click(card.getByRole("button", { name: "Save AI settings" }));
    await waitFor(() =>
      expect(toastSuccess).toHaveBeenCalledWith("AI settings saved. AI API key replaced."),
    );
  });

  it("removes the key after confirming Remove key", async () => {
    const api = fakeSettingsApi(
      overview({ ai_api_key: { kind: "ai_api_key", ...CONFIGURED_OK }, ai_provider: COMPATIBLE.ai_provider }),
    );
    renderWithClient(<SettingsView />);
    const card = await aiCard();
    await userEvent.click(card.getByRole("button", { name: "Remove" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText("Remove AI API key?")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove key" }));
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("AI API key removed."));
    expect(api.writes()).toEqual([
      { method: "DELETE", path: "/api/v1/settings/credentials/ai_api_key", body: "" },
    ]);
  });

  it("undecryptable key shows the re-enter state", async () => {
    fakeSettingsApi(
      overview({ ai_api_key: { kind: "ai_api_key", configured: true, status: "undecryptable", updated_at: null } }),
    );
    renderWithClient(<SettingsView />);
    const card = await aiCard();
    expect(card.getByText("Re-enter required")).toBeInTheDocument();
    expect(
      card.getByText("This key can't be decrypted with the current encryption keys. Paste it again to restore it."),
    ).toBeInTheDocument();
    expect(card.getByLabelText("API key")).toHaveAttribute("placeholder", "Paste the key again");
  });
});
