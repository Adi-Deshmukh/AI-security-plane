import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithClient } from "@/test-utils";

import { FindingDetailView } from "./finding-detail-view";
import { fakeFindingsApi, sampleFindingDetail } from "./test-api";

const { toastSuccess, toastError } = vi.hoisted(() => ({
  toastSuccess: vi.fn(),
  toastError: vi.fn(),
}));

vi.mock("sonner", async (importOriginal) => ({
  ...(await importOriginal<typeof import("sonner")>()),
  toast: Object.assign(vi.fn(), { success: toastSuccess, error: toastError }),
}));

const CANARY_RAW = "AKIAIOSFODNN7CANARYRAW";

describe("FindingDetailView", () => {
  beforeEach(() => {
    toastSuccess.mockClear();
    toastError.mockClear();
  });

  it("renders location, redacted evidence safely without undeclared raw fields, and full history", async () => {
    const detail = sampleFindingDetail({
      id: "finding-1",
      evidence: `key = "[REDACTED]"\n<script>alert(1)</script>`,
      raw_value: CANARY_RAW,
    });
    fakeFindingsApi({ details: { "finding-1": detail } });

    const { container } = renderWithClient(<FindingDetailView findingId="finding-1" />);

    await screen.findByRole("heading", { level: 1, name: "Hardcoded AWS Access Key" });
    expect(screen.getByText("SEC-AWS-KEY")).toBeInTheDocument();
    expect(screen.getAllByText("CWE-798").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("secrets")).toBeInTheDocument();
    expect(screen.getByText("src/config/aws.py:14")).toBeInTheDocument();
    const ghLink = screen.getByRole("link", { name: /Open on GitHub/ });
    expect(ghLink).toHaveAttribute("target", "_blank");
    expect(ghLink).toHaveAttribute("rel", "noopener noreferrer");

    // Redacted evidence shown safely as text; undeclared canary raw_value never leaks to DOM
    expect(screen.getByText(/\[REDACTED\]/)).toBeInTheDocument();
    expect(screen.getByText(/<script>alert\(1\)<\/script>/)).toBeInTheDocument();
    expect(container.innerHTML).not.toContain(CANARY_RAW);
    expect(container.querySelector("script")).toBeNull();

    // History timeline shows "Scanner" actor and no UI control sets fixed/reopened/removed
    expect(screen.getAllByText("Scanner").length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByRole("button", { name: /fixed|reopened|removed/i })).toBeNull();
    expect(screen.queryByRole("button", { name: "Unignore" })).toBeNull();
  });

  it("hides GitHub source link when source_url is null", async () => {
    const detail = sampleFindingDetail({ id: "finding-nourl", source_url: null });
    fakeFindingsApi({ details: { "finding-nourl": detail } });
    renderWithClient(<FindingDetailView findingId="finding-nourl" />);

    await screen.findByRole("heading", { level: 1, name: "Hardcoded AWS Access Key" });
    expect(screen.queryByRole("link", { name: /Open on GitHub/ })).toBeNull();
  });

  it("enforces ignore reason length, posts ignore and unignore, and surfaces 409 problem details", async () => {
    const detail = sampleFindingDetail({ id: "finding-ign", status: "open" });
    const api = fakeFindingsApi({ details: { "finding-ign": detail } });
    const { unmount } = renderWithClient(<FindingDetailView findingId="finding-ign" />);

    await screen.findByRole("heading", { level: 1, name: "Hardcoded AWS Access Key" });
    await userEvent.click(screen.getByRole("button", { name: "Ignore finding" }));

    const dialog = await screen.findByRole("alertdialog");
    const textarea = within(dialog).getByLabelText("Ignore reason");
    const submitBtn = within(dialog).getByRole("button", { name: "Confirm ignore" });
    expect(submitBtn).toBeDisabled();

    await userEvent.type(textarea, "ab");
    expect(within(dialog).getByText("Enter at least 3 characters.")).toBeInTheDocument();
    expect(submitBtn).toBeDisabled();

    await userEvent.clear(textarea);
    await userEvent.click(textarea);
    await userEvent.paste("x".repeat(501));
    expect(within(dialog).getByText(/Reason must be 500 characters or fewer/)).toBeInTheDocument();
    expect(submitBtn).toBeDisabled();

    await userEvent.clear(textarea);
    await userEvent.type(textarea, "Verified fake canary key in tests.");
    expect(submitBtn).toBeEnabled();
    await userEvent.click(submitBtn);

    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Finding ignored."));
    expect(await screen.findAllByText("Ignored")).not.toHaveLength(0);
    expect(
      screen.getAllByText("Verified fake canary key in tests.").length,
    ).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("You")).toBeInTheDocument();

    // Unignore restores active finding
    const unignoreBtn = screen.getByRole("button", { name: "Unignore" });
    await userEvent.click(unignoreBtn);
    await waitFor(() =>
      expect(toastSuccess).toHaveBeenCalledWith("Finding restored to active triage."),
    );
    expect(api.writes.map((w) => w.path)).toEqual([
      "/api/v1/findings/finding-ign/ignore",
      "/api/v1/findings/finding-ign/unignore",
    ]);
    unmount();

    // 409 error on ignore surfaces problem detail
    fakeFindingsApi({
      details: { "finding-409": sampleFindingDetail({ id: "finding-409", status: "open" }) },
      ignoreError: { status: 409, detail: "Fixed findings cannot be ignored." },
    });
    renderWithClient(<FindingDetailView findingId="finding-409" />);
    await userEvent.click(await screen.findByRole("button", { name: "Ignore finding" }));
    const dialog2 = await screen.findByRole("alertdialog");
    await userEvent.type(within(dialog2).getByLabelText("Ignore reason"), "Reason text.");
    await userEvent.click(within(dialog2).getByRole("button", { name: "Confirm ignore" }));
    await waitFor(() =>
      expect(toastError).toHaveBeenCalledWith("Fixed findings cannot be ignored."),
    );
  });
});
