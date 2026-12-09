import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithClient } from "@/test-utils";

import { SettingsView } from "./settings-view";
import { fakeSettingsApi } from "./test-api";

const { toastSuccess } = vi.hoisted(() => ({ toastSuccess: vi.fn() }));
vi.mock("sonner", async (importOriginal) => ({
  ...(await importOriginal<typeof import("sonner")>()),
  toast: Object.assign(vi.fn(), { success: toastSuccess, error: vi.fn() }),
}));

async function scanningCard() {
  return within(await screen.findByRole("region", { name: "Scanning preferences" }));
}

async function setMaxSize(card: Awaited<ReturnType<typeof scanningCard>>, value: string) {
  const input = card.getByLabelText("Max file size (KB)");
  await userEvent.clear(input);
  if (value) await userEvent.type(input, value);
}

describe("ScanningSection", () => {
  beforeEach(() => toastSuccess.mockClear());

  it("renders the stored preferences", async () => {
    fakeSettingsApi();
    renderWithClient(<SettingsView />);
    const card = await scanningCard();
    expect(card.getByRole("combobox", { name: "Minimum severity" })).toHaveTextContent("Low");
    for (const name of ["Code analysis (AI + pattern rules)", "Secrets", "Dependencies"]) {
      expect(card.getByRole("checkbox", { name })).toBeChecked();
    }
    expect(card.getByText("(No dependency rules yet)")).toBeInTheDocument();
    // Quick task 261209-0o7: the SAST category also switches AI analysis on or off.
    expect(
      card.getByText("(Controls AI analysis and regex code-pattern rules)"),
    ).toBeInTheDocument();
    expect(card.queryByText("SAST")).toBeNull();
    const size = card.getByLabelText("Max file size (KB)");
    expect(size).toHaveValue(1024);
    expect(size).toHaveClass("tabular-nums");
    expect(card.getByLabelText("Excluded paths")).toHaveClass("font-mono");
  });

  it("requires at least one category", async () => {
    const api = fakeSettingsApi();
    renderWithClient(<SettingsView />);
    const card = await scanningCard();
    for (const name of ["Code analysis (AI + pattern rules)", "Secrets", "Dependencies"]) {
      await userEvent.click(card.getByRole("checkbox", { name }));
    }
    await userEvent.click(card.getByRole("button", { name: "Save scanning preferences" }));
    expect(card.getByText("Select at least one scanner category.")).toBeInTheDocument();
    expect(api.writes()).toEqual([]);
  });

  it("enforces the 50-glob limit client-side", async () => {
    const api = fakeSettingsApi();
    renderWithClient(<SettingsView />);
    const card = await scanningCard();
    const globs = Array.from({ length: 52 }, (_, i) => `dir${i}/**`).join("\n");
    const textarea = card.getByLabelText("Excluded paths");
    await userEvent.click(textarea);
    await userEvent.paste(globs);
    await userEvent.click(card.getByRole("button", { name: "Save scanning preferences" }));
    expect(card.getByText("Up to 50 paths. Remove 2 to save.")).toBeInTheDocument();
    expect(api.writes()).toEqual([]);
  });

  it.each(["0", "10241", "1.5", ""])("rejects max file size %j", async (value) => {
    const api = fakeSettingsApi();
    renderWithClient(<SettingsView />);
    const card = await scanningCard();
    await setMaxSize(card, value);
    await userEvent.click(card.getByRole("button", { name: "Save scanning preferences" }));
    expect(card.getByText("Enter a whole number from 1 to 10240.")).toBeInTheDocument();
    expect(card.getByLabelText("Max file size (KB)")).toHaveAttribute("aria-invalid", "true");
    expect(api.writes()).toEqual([]);
  });

  it("saves trimmed, non-empty globs and toasts", async () => {
    const api = fakeSettingsApi();
    renderWithClient(<SettingsView />);
    const card = await scanningCard();
    await userEvent.click(card.getByRole("checkbox", { name: "Dependencies" }));
    const textarea = card.getByLabelText("Excluded paths");
    await userEvent.click(textarea);
    await userEvent.paste("  vendor/**  \n\nnode_modules/**\n");
    await setMaxSize(card, "2048");
    await userEvent.click(card.getByRole("button", { name: "Save scanning preferences" }));

    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Scanning preferences saved."));
    expect(JSON.parse(api.writes()[0].body)).toEqual({
      min_severity: "low",
      enabled_categories: ["sast", "secrets"],
      excluded_globs: ["vendor/**", "node_modules/**"],
      max_file_size_kb: 2048,
    });
  });
});
