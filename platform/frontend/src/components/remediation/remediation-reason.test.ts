import { describe, expect, it } from "vitest";

import {
  REMEDIATION_REASON_COPY,
  describeRemediationReason,
  formatReasonCode,
} from "./remediation-reason";

/** Every code in the backend enum (12 rejected + 6 failed). */
const BACKEND_CODES = [
  "schema_invalid",
  "range_outside_window",
  "redacted_range",
  "path_mismatch",
  "path_escape",
  "path_denied",
  "binary_file",
  "size_limit",
  "apply_mismatch",
  "non_utf8",
  "redaction_placeholder",
  "no_op",
  "ai_not_configured",
  "provider_error",
  "provider_timeout",
  "source_unavailable",
  "worker_lost",
  "internal_error",
] as const;

const FALLBACK = "The proposal couldn't be used. Regenerate to try again.";

describe("describeRemediationReason", () => {
  it("has an entry for every backend code", () => {
    expect(BACKEND_CODES).toHaveLength(18);
    for (const code of BACKEND_CODES) {
      expect(REMEDIATION_REASON_COPY[code], code).toBeTruthy();
      expect(describeRemediationReason(code), code).toBe(REMEDIATION_REASON_COPY[code]);
    }
  });

  it("keeps the UI-SPEC copy for representative codes", () => {
    expect(describeRemediationReason("schema_invalid")).toBe(
      "The AI response wasn't in the required format, so no patch was built. Regenerate to try again.",
    );
    expect(describeRemediationReason("redacted_range")).toBe(
      "The AI tried to rewrite lines that were masked from it, so the change was discarded. Regenerate to try again.",
    );
  });

  it("appends the Checker Revision 4 recovery hints", () => {
    expect(describeRemediationReason("path_denied")).toMatch(
      / Regenerating won't help for this file\.$/,
    );
    expect(describeRemediationReason("binary_file")).toMatch(
      / Regenerating won't help for this file\.$/,
    );
    for (const code of ["non_utf8", "no_op", "path_escape", "apply_mismatch"] as const) {
      expect(describeRemediationReason(code), code).toMatch(/ Regenerate to try again\.$/);
    }
  });

  it("falls back safely for unknown, null or undefined codes", () => {
    expect(describeRemediationReason("something_new")).toBe(FALLBACK);
    expect(describeRemediationReason(null)).toBe(FALLBACK);
    expect(describeRemediationReason(undefined)).toBe(FALLBACK);
  });
});

describe("formatReasonCode", () => {
  it("upper-cases the backend code", () => {
    expect(formatReasonCode("path_denied")).toBe("PATH_DENIED");
  });
});
