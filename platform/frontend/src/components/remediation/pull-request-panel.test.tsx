import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { PullRequestOut } from "@/lib/api/pull-requests";
import { jsonResponse, problemResponse, renderWithClient } from "@/test-utils";

import { PullRequestPanel } from "./pull-request-panel";

const { toastSuccess, toastError } = vi.hoisted(() => ({
  toastSuccess: vi.fn(),
  toastError: vi.fn(),
}));

vi.mock("sonner", async (importOriginal) => ({
  ...(await importOriginal<typeof import("sonner")>()),
  toast: Object.assign(vi.fn(), { success: toastSuccess, error: toastError }),
}));

const REM_ID = "01900000-0000-7000-8000-0000000000aa";

function samplePr(overrides: Partial<PullRequestOut> = {}): PullRequestOut {
  return {
    id: "01900000-0000-7000-8000-0000000000bb",
    remediation_id: REM_ID,
    status: "open",
    revision: 1,
    pr_number: 12,
    pr_url: "https://github.com/acme/svc/pull/12",
    branch_name: "aiscp/fix-0190abcd-a1",
    base_branch: "main",
    base_sha: "a".repeat(40),
    head_sha: "b".repeat(40),
    merge_commit_sha: null,
    merged_at: null,
    branch_deleted: false,
    created_at: "2026-12-09T10:00:00Z",
    updated_at: "2026-12-09T10:00:00Z",
    notice: null,
    ...overrides,
  };
}

interface FakeOptions {
  initial?: PullRequestOut | null;
  merge?: PullRequestOut | { error: number; detail: string };
  refresh?: PullRequestOut;
  close?: PullRequestOut;
}

function fakePrApi(options: FakeOptions = {}) {
  let current = options.initial === undefined ? null : options.initial;
  const calls: string[] = [];
  const fetchMock = vi.fn(async (request: Request) => {
    const path = new URL(request.url).pathname;
    const method = request.method.toUpperCase();
    calls.push(`${method} ${path}`);
    const base = `/api/v1/remediations/${REM_ID}/pull-request`;
    if (method === "GET" && path === base) {
      return current === null ? problemResponse(404, { detail: "none" }) : jsonResponse(current);
    }
    if (method === "POST" && path === base) {
      current = samplePr();
      return jsonResponse(current, 201);
    }
    if (method === "POST" && path === `${base}/refresh`) {
      current = options.refresh ?? current;
      return jsonResponse(current);
    }
    if (method === "POST" && path === `${base}/merge`) {
      const result = options.merge ?? samplePr({ status: "merged" });
      if ("error" in result) return problemResponse(result.error, { detail: result.detail });
      current = result;
      return jsonResponse(current);
    }
    if (method === "POST" && path === `${base}/close`) {
      current = options.close ?? samplePr({ status: "closed", branch_deleted: true });
      return jsonResponse(current);
    }
    throw new Error(`unexpected ${method} ${path}`);
  });
  vi.stubGlobal("fetch", fetchMock);
  return { calls };
}

function renderPanel() {
  return renderWithClient(<PullRequestPanel remediationId={REM_ID} />);
}

beforeEach(() => {
  toastSuccess.mockClear();
  toastError.mockClear();
});

describe("PullRequestPanel", () => {
  it("says the platform opens the PR automatically and offers Open now as a fallback", async () => {
    const api = fakePrApi();
    renderPanel();
    expect(
      await screen.findByText(/The platform is opening the pull request automatically/),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Open now" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(
      within(dialog).getByText(/commits only this reviewed patch at the scanned location/),
    ).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Create pull request" }));

    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Pull request #12 opened."));
    const link = await screen.findByRole("link", { name: /Pull request #12/ });
    expect(link).toHaveAttribute("href", "https://github.com/acme/svc/pull/12");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getByText("aiscp/fix-0190abcd-a1 → main")).toBeInTheDocument();
    expect(api.calls).toContain(`POST /api/v1/remediations/${REM_ID}/pull-request`);
  });

  it("merges an open PR and shows the merged state with the branch deleted", async () => {
    fakePrApi({
      initial: samplePr(),
      merge: samplePr({
        status: "merged",
        merge_commit_sha: "c".repeat(40),
        merged_at: "2026-12-09T10:05:00Z",
        branch_deleted: true,
      }),
    });
    renderPanel();
    await userEvent.click(await screen.findByRole("button", { name: "Merge" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText("Merge pull request #12?")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Merge" }));

    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Pull request #12 merged."));
    expect(await screen.findByText(/Merged into main/)).toBeInTheDocument();
    expect(screen.getByText("ccccccc")).toBeInTheDocument();
    expect(screen.getByText(/branch aiscp\/fix-0190abcd-a1 deleted/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Merge" })).toBeNull();
  });

  it("shows the rebuild notice when the base changed under the PR", async () => {
    const notice =
      "The default branch changed under pull request #12, so the fix was rebuilt on the latest code as #13. Review it, then press Merge.";
    fakePrApi({
      initial: samplePr(),
      merge: samplePr({ pr_number: 13, revision: 2, notice }),
    });
    renderPanel();
    await userEvent.click(await screen.findByRole("button", { name: "Merge" }));
    await userEvent.click(
      within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Merge" }),
    );
    expect(await screen.findByText(notice)).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: /Pull request #13/ })).toBeInTheDocument();
  });

  it("surfaces the API's refusal detail when merge is refused", async () => {
    const detail =
      "The pull request has commits the platform did not create. Review and merge it on GitHub.";
    fakePrApi({ initial: samplePr(), merge: { error: 409, detail } });
    renderPanel();
    await userEvent.click(await screen.findByRole("button", { name: "Merge" }));
    await userEvent.click(
      within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Merge" }),
    );
    expect(await screen.findByText(detail)).toBeInTheDocument();
    expect(toastError).toHaveBeenCalledWith(detail);
  });

  it("refreshes an open PR once on load and picks up a merge done on GitHub", async () => {
    const api = fakePrApi({
      initial: samplePr(),
      refresh: samplePr({
        status: "merged",
        merge_commit_sha: "d".repeat(40),
        merged_at: "2026-12-09T10:05:00Z",
        branch_deleted: true,
      }),
    });
    renderPanel();
    expect(await screen.findByText(/Merged into main/)).toBeInTheDocument();
    expect(
      api.calls.filter((c) => c.endsWith("/pull-request/refresh")),
    ).toHaveLength(1);
  });

  it("offers a new PR after the previous one was closed", async () => {
    fakePrApi({ initial: samplePr({ status: "closed" }) });
    renderPanel();
    expect(await screen.findByText(/was closed without merging/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create new pull request" })).toBeInTheDocument();
  });

  it("closes an open PR without merging after confirmation", async () => {
    const api = fakePrApi({ initial: samplePr() });
    renderPanel();
    await userEvent.click(await screen.findByRole("button", { name: "Close" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText("Close pull request #12 without merging?")).toBeInTheDocument();
    expect(within(dialog).getByText(/won't open this fix again/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Close pull request" }));

    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Pull request #12 closed."));
    expect(await screen.findByText(/was closed without merging/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Merge" })).toBeNull();
    expect(api.calls).toContain(`POST /api/v1/remediations/${REM_ID}/pull-request/close`);
  });

  it("cancelling the close dialog leaves the PR open", async () => {
    const api = fakePrApi({ initial: samplePr() });
    renderPanel();
    await userEvent.click(await screen.findByRole("button", { name: "Close" }));
    const dialog = await screen.findByRole("alertdialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.getByRole("button", { name: "Merge" })).toBeInTheDocument();
    expect(api.calls).not.toContain(`POST /api/v1/remediations/${REM_ID}/pull-request/close`);
  });
});
