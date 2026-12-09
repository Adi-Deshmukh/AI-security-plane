/**
 * Reason-code -> human copy map for remediation alerts.
 *
 * Keys are the lowercase backend codes (12 rejected + 6 failed). Only this mapped copy and the
 * code itself are ever rendered: provider error text or exception messages never reach the UI.
 * Recovery hints come from Checker Revision 4 (binding).
 */

const REGENERATE_HINT = " Regenerate to try again.";
const WONT_HELP_HINT = " Regenerating won't help for this file.";

export const REMEDIATION_REASON_COPY: Record<string, string> = {
  // rejected by deterministic patch guards
  schema_invalid:
    "The AI response wasn't in the required format, so no patch was built. Regenerate to try again.",
  range_outside_window:
    "The AI tried to edit lines outside the code it was shown or away from the finding. The change was discarded.",
  redacted_range:
    "The AI tried to rewrite lines that were masked from it, so the change was discarded. Regenerate to try again.",
  path_mismatch:
    "The patch targeted a different file than the one with the finding. Only single-file fixes to the finding's file are allowed.",
  path_escape: "The patch pointed outside the repository. It was discarded." + REGENERATE_HINT,
  path_denied:
    "The finding's file is on the protected list (for example CI workflows, lockfiles or `.git`), so fixes can't be proposed for it." +
    WONT_HELP_HINT,
  binary_file: "The file is binary, so it can't be patched." + WONT_HELP_HINT,
  size_limit:
    "The patch exceeded the size limits for changed lines or file size. Regenerate for a smaller change.",
  apply_mismatch:
    "The patch didn't match the file at the scanned commit, so it can't be applied cleanly." +
    REGENERATE_HINT,
  non_utf8: "The patched file wasn't valid UTF-8 text." + REGENERATE_HINT,
  redaction_placeholder:
    "The patch contained a masked-secret placeholder instead of a real fix. It was discarded.",
  no_op: "The patch made no changes to the file." + REGENERATE_HINT,
  // failed before a proposal could be evaluated
  ai_not_configured:
    "No usable AI provider configuration was found. Check AI provider settings, then regenerate.",
  provider_error:
    "The AI provider returned an error. Check the provider settings or try again later.",
  provider_timeout: "The AI provider didn't respond within the time budget. Try again.",
  source_unavailable:
    "The file couldn't be read at the scanned commit. Check repository access, then regenerate.",
  worker_lost: "The background job stopped before finishing. Regenerate to try again.",
  internal_error: "Something went wrong while generating the proposal. Try again.",
};

const FALLBACK_COPY = "The proposal couldn't be used. Regenerate to try again.";

export function describeRemediationReason(code: string | null | undefined): string {
  if (code && Object.hasOwn(REMEDIATION_REASON_COPY, code)) {
    return REMEDIATION_REASON_COPY[code];
  }
  return FALLBACK_COPY;
}

/** `path_denied` -> `PATH_DENIED` (the mono code shown under an alert). */
export function formatReasonCode(code: string): string {
  return code.toUpperCase();
}
