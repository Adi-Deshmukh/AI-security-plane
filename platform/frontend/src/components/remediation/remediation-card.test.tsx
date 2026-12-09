import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { sampleFindingDetail } from "@/components/findings/test-api";
import type { RemediationOut } from "@/lib/api/remediations";
import { renderWithClient } from "@/test-utils";

import { RemediationCard } from "./remediation-card";
import {
  REMEDIATION_FINDING_ID,
  fakeRemediationApi,
  sampleRemediation,
  sampleRemediationList,
} from "./test-api";

const { toastSuccess, toastError } = vi.hoisted(() => ({
  toastSuccess: vi.fn(),
  toastError: vi.fn(),
}));

vi.mock("sonner", async (importOriginal) => ({
  ...(await importOriginal<typeof import("sonner")>()),
  toast: Object.assign(vi.fn(), { success: toastSuccess, error: toastError }),
}));

const NOTICE = "Static checks only";

function finding(overrides: Parameters<typeof sampleFindingDetail>[0] = {}) {
  return sampleFindingDetail({ id: REMEDIATION_FINDING_ID, ...overrides });
}

function list(status: RemediationOut["status"], overrides: Partial<RemediationOut> = {}) {
  return sampleRemediationList({
    current: sampleRemediation({ status, ...overrides }),
  });
}

function renderCard(overrides: Parameters<typeof sampleFindingDetail>[0] = {}) {
  return renderWithClient(<RemediationCard finding={finding(overrides)} />);
}

function getCalls(api: { calls: string[] }, fragment: string) {
  return api.calls.filter((call) => call.includes(fragment)).length;
}

beforeEach(() => {
  toastSuccess.mockClear();
  toastError.mockClear();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("RemediationCard", () => {
  it("proposes a fix from the empty state and focuses the status region", async () => {
    const api = fakeRemediationApi({
      sequence: [sampleRemediationList({ current: null, attempts_used: 0 })],
    });
    renderCard();
    const propose = await screen.findByRole("button", { name: "Propose fix" });
    await waitFor(() => expect(propose).toBeEnabled());
    expect(screen.getByRole("heading", { name: "No fix proposed yet" })).toBeInTheDocument();

    await userEvent.click(propose);

    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Fix requested."));
    expect(getCalls(api, "POST /api/v1/findings/")).toBe(1);
    await waitFor(() =>
      expect(document.activeElement).toHaveAttribute("tabindex", "-1"),
    );
  });

  it("disables Propose fix and links to settings when AI is not configured", async () => {
    fakeRemediationApi({
      sequence: [sampleRemediationList({ current: null })],
      settingsAiConfigured: false,
    });
    renderCard();
    const propose = await screen.findByRole("button", { name: "Propose fix" });
    await waitFor(() => expect(propose).toBeDisabled());
    expect(
      screen.getByText(/No AI provider is configured\. Add a provider and API key in Settings/),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Configure AI provider" })).toHaveAttribute(
      "href",
      "/settings#ai",
    );
  });

  it("shows the ineligible copy without a Propose button for ignored findings", async () => {
    fakeRemediationApi({ sequence: [sampleRemediationList({ current: null })] });
    renderCard({ status: "ignored" });
    expect(
      await screen.findByText("AI fixes are available for open and reopened findings."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Propose fix" })).toBeNull();
  });

  it("polls queued -> running -> proposed and then stops", async () => {
    vi.useFakeTimers();
    const api = fakeRemediationApi({
      sequence: [list("queued", { diff: null }), list("running", { diff: null }), list("proposed")],
    });
    renderCard();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(50);
    });
    expect(screen.getByText("Queued")).toBeInTheDocument();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2050);
    });
    expect(screen.getByText("Generating")).toBeInTheDocument();
    expect(
      screen.getByText("Generating a proposal. This usually takes under a minute."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Regenerate fix" })).toBeNull();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2050);
    });
    expect(screen.getByText("Awaiting review")).toBeInTheDocument();
    const callsAtProposal = getCalls(api, "GET /api/v1/findings/");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(6000);
    });
    expect(getCalls(api, "GET /api/v1/findings/")).toBe(callsAtProposal);
  });

  it("renders a proposal with notice, diff, checks, provenance and action bar", async () => {
    fakeRemediationApi({ sequence: [sampleRemediationList()] });
    renderCard();

    expect(await screen.findByText(NOTICE)).toBeInTheDocument();
    expect(screen.getByText("Awaiting review")).toBeInTheDocument();
    expect(
      screen.getByText("No sandbox or runtime validation was performed. This patch passed deterministic patch guards and a static re-scan of the changed file; it has not been run, built or exercised. Review the diff before accepting."),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Proposed diff for src/config/aws.py")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Model explanation" })).toBeInTheDocument();
    expect(
      screen.getByText("AI-generated text. Treat it as a suggestion, not a security assessment."),
    ).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Patch checks" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Provenance" })).toBeInTheDocument();
    expect(screen.getByText("sha256:dddddddddddd")).toBeInTheDocument();
    expect(screen.getByText("abcdef1")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Regenerate fix" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Dismiss proposal" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Accept fix" })).toBeEnabled();
    expect(screen.getByText("1 of 5 attempts used")).toBeInTheDocument();
  });

  it("blocks Accept when a check failed and points to the visible helper", async () => {
    fakeRemediationApi({
      sequence: [
        sampleRemediationList({
          current: sampleRemediation({
            accept_allowed: false,
            checks: [
              { name: "patch_guards", result: "passed", rule_id: null, line: null, new_findings: [] },
              {
                name: "originating_rule",
                result: "failed",
                rule_id: "SEC-AWS-KEY",
                line: 14,
                new_findings: [],
              },
              { name: "new_findings", result: "passed", rule_id: null, line: null, new_findings: [] },
            ],
          }),
        }),
      ],
    });
    renderCard();
    const accept = await screen.findByRole("button", { name: "Accept fix" });
    expect(accept).toBeDisabled();
    const helperId = accept.getAttribute("aria-describedby");
    expect(helperId).toBeTruthy();
    expect(document.getElementById(helperId ?? "")?.textContent).toBe(
      "Accept is unavailable because a patch check failed. Dismiss this proposal or regenerate it.",
    );
  });

  it("accepts through the confirmation dialog and shows the accepted view", async () => {
    fakeRemediationApi({ sequence: [sampleRemediationList()] });
    renderCard();
    await userEvent.click(await screen.findByRole("button", { name: "Accept fix" }));

    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText("Accept this fix?")).toBeInTheDocument();
    expect(
      within(dialog).getByText(/This records your approval of attempt 1\./),
    ).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Accept fix" }));

    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Fix accepted."));
    expect(
      await screen.findByText(/Pull request creation is not available yet\./),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Regenerate fix" })).toBeNull();
  });

  it("shows the conflict alert and refetches when accept returns 409", async () => {
    const api = fakeRemediationApi({ sequence: [sampleRemediationList()], acceptError: 409 });
    renderCard();
    await userEvent.click(await screen.findByRole("button", { name: "Accept fix" }));
    const dialog = await screen.findByRole("alertdialog");
    const before = getCalls(api, "GET /api/v1/findings/");
    await userEvent.click(within(dialog).getByRole("button", { name: "Accept fix" }));

    expect(
      await screen.findByText(
        "This proposal changed since you loaded it. The latest state is shown below.",
      ),
    ).toBeInTheDocument();
    await waitFor(() => expect(getCalls(api, "GET /api/v1/findings/")).toBeGreaterThan(before));
  });

  it("renders a rejected attempt as reason + code only, with Regenerate as the only action", async () => {
    fakeRemediationApi({
      sequence: [
        sampleRemediationList({
          current: sampleRemediation({
            status: "rejected",
            reason_code: "path_denied",
            diff: null,
            diff_sha256: null,
            explanation: null,
            checks: [],
            accept_allowed: false,
          }),
        }),
      ],
    });
    const { container } = renderCard();

    expect((await screen.findAllByText("Rejected by patch checks")).length).toBeGreaterThanOrEqual(
      1,
    );
    expect(screen.getByText("Reason code: PATH_DENIED")).toBeInTheDocument();
    expect(
      screen.getByText(/Regenerating won't help for this file\.$/),
    ).toBeInTheDocument();
    expect(screen.getByText("No sandbox or runtime validation was performed.")).toBeInTheDocument();
    expect(container.textContent).not.toContain("Model explanation");
    expect(screen.getByRole("button", { name: "Regenerate fix" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Accept fix" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Dismiss proposal" })).toBeNull();
  });

  it("renders a failed attempt with a fixed code and no patch", async () => {
    fakeRemediationApi({
      sequence: [
        sampleRemediationList({
          current: sampleRemediation({
            status: "failed",
            reason_code: "provider_timeout",
            diff: null,
            diff_sha256: null,
            explanation: null,
            checks: [],
            accept_allowed: false,
          }),
        }),
      ],
    });
    renderCard();
    expect((await screen.findAllByText("Generation failed")).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Reason code: PROVIDER_TIMEOUT")).toBeInTheDocument();
    expect(screen.getByText("No sandbox or runtime validation was performed.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Regenerate fix" })).toBeInTheDocument();
  });

  it("renders a dismissed attempt with its line and Regenerate only", async () => {
    fakeRemediationApi({
      sequence: [
        sampleRemediationList({
          current: sampleRemediation({
            status: "dismissed",
            diff: null,
            checks: [],
            accept_allowed: false,
          }),
        }),
      ],
    });
    renderCard();
    expect(await screen.findByText(/You dismissed attempt 1 /)).toBeInTheDocument();
    expect(screen.getByText("No sandbox or runtime validation was performed.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Regenerate fix" })).toBeInTheDocument();
  });

  it("confirms regeneration from a proposal but fires directly from a rejection", async () => {
    fakeRemediationApi({ sequence: [sampleRemediationList()] });
    const first = renderCard();
    await userEvent.click(await screen.findByRole("button", { name: "Regenerate fix" }));
    expect(await screen.findByText("Regenerate fix?")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Keep current proposal" }));
    first.unmount();

    const api = fakeRemediationApi({
      sequence: [
        sampleRemediationList({
          current: sampleRemediation({
            status: "rejected",
            reason_code: "no_op",
            diff: null,
            checks: [],
            accept_allowed: false,
          }),
        }),
      ],
    });
    renderCard();
    await userEvent.click(await screen.findByRole("button", { name: "Regenerate fix" }));
    await waitFor(() => expect(getCalls(api, "POST /api/v1/findings/")).toBe(1));
    expect(screen.queryByText("Regenerate fix?")).toBeNull();
  });

  it("disables Regenerate at the attempt cap and shows the cap copy", async () => {
    fakeRemediationApi({
      sequence: [sampleRemediationList({ attempts_used: 5, attempt_cap: 5 })],
    });
    renderCard();
    expect(await screen.findByRole("button", { name: "Regenerate fix" })).toBeDisabled();
    expect(
      screen.getByText(
        "Attempt limit reached (5 per finding). No more fixes can be requested for this finding.",
      ),
    ).toBeInTheDocument();
  });

  it("warns to rotate a secret for secrets-category findings", async () => {
    fakeRemediationApi({ sequence: [sampleRemediationList()] });
    renderCard({ category: "secrets" });
    expect(
      await screen.findByText(
        "Rotate this secret. The patch removes the literal from the file, but the value remains in git history and anywhere it was already used.",
      ),
    ).toBeInTheDocument();
  });

  it("renders untrusted explanation literally with no anchors", async () => {
    fakeRemediationApi({
      sequence: [
        sampleRemediationList({
          current: sampleRemediation({
            explanation:
              '<a href="javascript:alert(1)">x</a> and [x](https://evil.example) are inert',
          }),
        }),
      ],
    });
    const { container } = renderCard({ category: "injection" });
    await screen.findByText(/are inert/);
    expect(container.querySelector("a")).toBeNull();
    expect(container.textContent).toContain('<a href="javascript:alert(1)">x</a>');
    expect(container.textContent).toContain("[x](https://evil.example)");
  });

  it.each([
    ["proposed", sampleRemediationList()],
    [
      "accepted",
      sampleRemediationList({
        current: sampleRemediation({ status: "accepted", accept_allowed: false }),
      }),
    ],
    [
      "rejected",
      sampleRemediationList({
        current: sampleRemediation({
          status: "rejected",
          reason_code: "schema_invalid",
          diff: null,
          checks: [],
          accept_allowed: false,
        }),
      }),
    ],
    [
      "failed",
      sampleRemediationList({
        current: sampleRemediation({
          status: "failed",
          reason_code: "internal_error",
          diff: null,
          checks: [],
          accept_allowed: false,
        }),
      }),
    ],
    [
      "dismissed",
      sampleRemediationList({
        current: sampleRemediation({ status: "dismissed", checks: [], accept_allowed: false }),
      }),
    ],
  ])("never claims more than static checks for a %s attempt", async (_name, entry) => {
    fakeRemediationApi({ sequence: [entry] });
    const { container } = renderCard();
    await screen.findByText("AI Fix Proposal");
    await waitFor(() => expect(container.textContent).not.toBe(""));

    const text =
      container.textContent?.replaceAll(
        "No sandbox or runtime validation was performed.",
        "",
      ) ?? "";
    expect(text).not.toMatch(/validated|tested|verified/i);
    expect(text).not.toMatch(/safe|secure fix|guaranteed/i);
  });
});
