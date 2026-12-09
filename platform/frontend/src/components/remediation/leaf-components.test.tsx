import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { PatchCheckOut } from "@/lib/api/remediations";

import { PatchChecksList } from "./patch-checks-list";
import { CheckResultBadge, RemediationStatusBadge } from "./remediation-status-badge";
import { StaticChecksNotice } from "./static-checks-notice";

const NOTICE_BODY =
  "No sandbox or runtime validation was performed. This patch passed deterministic patch guards and a static re-scan of the changed file; it has not been run, built or exercised. Review the diff before accepting.";

describe("RemediationStatusBadge", () => {
  it.each([
    ["queued", "Queued"],
    ["running", "Generating"],
    ["proposed", "Awaiting review"],
    ["rejected", "Rejected by patch checks"],
    ["failed", "Generation failed"],
    ["accepted", "Accepted"],
    ["dismissed", "Dismissed"],
    ["superseded", "Superseded"],
    ["something_new", "something_new"],
  ])("maps %s to %s", (status, label) => {
    render(<RemediationStatusBadge status={status} />);
    expect(screen.getByText(label)).toBeInTheDocument();
  });
});

describe("CheckResultBadge", () => {
  it.each([
    ["passed", "Passed"],
    ["failed", "Failed"],
    ["not_applicable", "Not applicable"],
  ])("maps %s to %s", (result, label) => {
    render(<CheckResultBadge result={result} />);
    expect(screen.getByText(label)).toBeInTheDocument();
  });
});

function check(overrides: Partial<PatchCheckOut>): PatchCheckOut {
  return {
    name: "patch_guards",
    result: "passed",
    new_findings: [],
    ...overrides,
  } as PatchCheckOut;
}

describe("PatchChecksList", () => {
  it("renders passed originating-rule detail with the rule id and line", () => {
    const { container } = render(
      <PatchChecksList
        checks={[
          check({ name: "patch_guards" }),
          check({ name: "originating_rule", result: "passed", rule_id: "INJ-EVAL", line: 7 }),
          check({ name: "new_findings", result: "passed" }),
        ]}
        thresholdSeverity="low"
      />,
    );
    expect(screen.getByText("Patch checks")).toBeInTheDocument();
    expect(
      screen.getByText("Static re-scan of the patched file. No repository code was executed."),
    ).toBeInTheDocument();
    expect(screen.getByText("Path, size, apply and content guards passed.")).toBeInTheDocument();
    expect(container.textContent).toContain("Rule INJ-EVAL no longer matches near line 7.");
    expect(screen.getByText("No new findings.")).toBeInTheDocument();
    expect(screen.getByText("Fails when a new finding is low or higher.")).toBeInTheDocument();
  });

  it("renders failed, not-applicable and new-findings details", () => {
    const { container } = render(
      <PatchChecksList
        checks={[
          check({ name: "originating_rule", result: "failed", rule_id: "INJ-EVAL", line: 9 }),
          check({
            name: "new_findings",
            result: "failed",
            new_findings: [
              { rule_id: "CRY-MD5", severity: "medium", line: 3 },
              { rule_id: "INJ-SQL", severity: "high", line: 8 },
            ],
          }),
        ]}
        thresholdSeverity="medium"
      />,
    );
    expect(container.textContent).toContain("Rule INJ-EVAL still matches near line 9.");
    expect(screen.getByText("2 new finding(s) in the patched file.")).toBeInTheDocument();
    expect(screen.getByText("CRY-MD5")).toBeInTheDocument();
    expect(screen.getByText("line 3")).toBeInTheDocument();
    expect(screen.getByText("INJ-SQL")).toBeInTheDocument();
    expect(screen.getByText("line 8")).toBeInTheDocument();
    expect(screen.getByText("Fails when a new finding is medium or higher.")).toBeInTheDocument();
  });

  it("explains the not-applicable originating rule for AI-scanner findings", () => {
    render(
      <PatchChecksList
        checks={[check({ name: "originating_rule", result: "not_applicable" })]}
        thresholdSeverity={null}
      />,
    );
    expect(
      screen.getByText(
        "This finding came from the AI scanner, so there is no deterministic rule to re-run.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Fails when a new finding/)).toBeNull();
  });
});

describe("StaticChecksNotice", () => {
  it("renders the locked full copy without an alert role or close button", () => {
    const { container } = render(<StaticChecksNotice variant="full" />);
    expect(screen.getByText("Static checks only")).toBeInTheDocument();
    expect(screen.getByText(NOTICE_BODY)).toBeInTheDocument();
    expect(container.querySelector('[role="alert"]')).toBeNull();
    expect(container.querySelector("button")).toBeNull();
  });

  it("renders exactly the one-line short copy", () => {
    const { container } = render(<StaticChecksNotice variant="short" />);
    expect(container.textContent?.trim()).toBe("No sandbox or runtime validation was performed.");
    expect(container.querySelector('[role="alert"]')).toBeNull();
  });
});
