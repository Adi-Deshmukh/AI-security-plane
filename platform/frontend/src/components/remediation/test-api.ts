import { vi } from "vitest";

import { sampleFindingDetail } from "@/components/findings/test-api";
import type { FindingDetailOut } from "@/lib/api/findings";
import type { RemediationListOut, RemediationOut } from "@/lib/api/remediations";
import type { SettingsOverview } from "@/lib/api/settings";
import { jsonResponse, problemResponse } from "@/test-utils";

export const REMEDIATION_FINDING_ID = "01970000-0000-7000-8000-000000000501";
export const REMEDIATION_ID = "01970000-0000-7000-8000-000000000401";

const SMALL_DIFF =
  '--- a/src/config/aws.py\n+++ b/src/config/aws.py\n@@ -14,1 +14,1 @@\n-AWS_KEY = "AKIACANARYTEST000001"\n+AWS_KEY = os.environ["AWS_ACCESS_KEY_ID"]\n';

export function sampleRemediation(overrides: Partial<RemediationOut> = {}): RemediationOut {
  return {
    id: REMEDIATION_ID,
    finding_id: REMEDIATION_FINDING_ID,
    repository_id: "01970000-0000-7000-8000-000000000101",
    attempt_number: 1,
    status: "proposed",
    reason_code: null,
    created_at: "2026-12-09T10:00:00Z",
    started_at: "2026-12-09T10:00:01Z",
    finished_at: "2026-12-09T10:00:05Z",
    decided_at: null,
    commit_sha: "abcdef1234567890abcdef1234567890abcdef12",
    file_path: "src/config/aws.py",
    blob_sha: "1".repeat(40),
    provider: "openai",
    model: "gpt-test",
    prompt_version: "2026-12-09.1",
    diff: SMALL_DIFF,
    diff_sha256: "d".repeat(64),
    explanation: "Read the key from the environment and rotate the exposed value.",
    model_confidence: "high",
    edit_start_line: 14,
    edit_end_line: 14,
    checks: [
      { name: "patch_guards", result: "passed", rule_id: null, line: null, new_findings: [] },
      {
        name: "originating_rule",
        result: "passed",
        rule_id: "SEC-AWS-KEY",
        line: 14,
        new_findings: [],
      },
      { name: "new_findings", result: "passed", rule_id: null, line: null, new_findings: [] },
    ],
    threshold_severity: "low",
    static_only: true,
    validation_notice: "No sandbox or runtime validation was performed.",
    accept_allowed: true,
    ...overrides,
  };
}

export function sampleRemediationList(
  overrides: Partial<RemediationListOut> = {},
): RemediationListOut {
  return {
    current: sampleRemediation(),
    history: [],
    attempts_used: 1,
    attempt_cap: 5,
    eligible: true,
    ...overrides,
  };
}

export function sampleSettingsOverview(aiConfigured = true): SettingsOverview {
  return {
    ai_provider: aiConfigured
      ? {
          provider: "openai",
          model: "gpt-test",
          base_url: null,
          updated_at: "2026-12-09T09:00:00Z",
        }
      : null,
    ai_api_key: {
      kind: "ai_api_key",
      configured: aiConfigured,
      status: aiConfigured ? "ok" : null,
      updated_at: aiConfigured ? "2026-12-09T09:00:00Z" : null,
    },
    github: { kind: "github_pat", configured: false, status: null, updated_at: null },
    scanning: {
      customized: false,
      enabled_categories: ["sast", "secrets", "dependencies"],
      excluded_globs: [],
      max_file_size_kb: 1024,
      min_severity: "info",
      updated_at: null,
    },
  };
}

export interface FakeRemediationApiOptions {
  /** GET responses, consumed one per call; the last entry repeats (simulates polling). */
  sequence?: RemediationListOut[];
  requestStatus?: number;
  acceptError?: number;
  dismissError?: number;
  settingsAiConfigured?: boolean;
  findingDetail?: FindingDetailOut;
  settingsError?: number;
}

export function fakeRemediationApi(options: FakeRemediationApiOptions = {}) {
  const sequence = structuredClone(options.sequence ?? [sampleRemediationList()]);
  let index = 0;
  const detail = options.findingDetail ?? sampleFindingDetail({ id: REMEDIATION_FINDING_ID });
  const calls: string[] = [];

  function sequenceAt(): RemediationListOut {
    const entry = sequence[Math.min(index, sequence.length - 1)];
    index += 1;
    return entry;
  }

  function setCurrent(patch: Partial<RemediationOut>): RemediationOut {
    const base = sequence[sequence.length - 1].current ?? sampleRemediation();
    const updated = { ...base, ...patch };
    for (const entry of sequence) {
      if (entry.current !== null || patch.status === "queued") entry.current = updated;
    }
    sequence[sequence.length - 1].current = updated;
    return updated;
  }

  const fetchMock = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    const path = url.pathname;
    const method = request.method.toUpperCase();
    calls.push(`${method} ${path}`);

    if (method === "GET" && /^\/api\/v1\/findings\/[^/]+\/remediations$/.test(path)) {
      return jsonResponse(sequenceAt());
    }
    if (method === "GET" && /^\/api\/v1\/findings\/[^/]+$/.test(path)) {
      return jsonResponse(detail);
    }
    if (method === "GET" && path === "/api/v1/settings") {
      if (options.settingsError) {
        return problemResponse(options.settingsError, { detail: "Settings unavailable." });
      }
      return jsonResponse(sampleSettingsOverview(options.settingsAiConfigured ?? true));
    }
    if (method === "POST" && /^\/api\/v1\/findings\/[^/]+\/remediations$/.test(path)) {
      if (options.requestStatus) {
        return problemResponse(options.requestStatus, { detail: "Request failed." });
      }
      return jsonResponse(setCurrent({ status: "queued", accept_allowed: false }), 201);
    }
    const accept = /^\/api\/v1\/remediations\/([^/]+)\/accept$/.exec(path);
    if (method === "POST" && accept) {
      if (options.acceptError) {
        return problemResponse(options.acceptError, { detail: "Proposal changed." });
      }
      return jsonResponse(setCurrent({ status: "accepted", accept_allowed: false }));
    }
    const dismiss = /^\/api\/v1\/remediations\/([^/]+)\/dismiss$/.exec(path);
    if (method === "POST" && dismiss) {
      if (options.dismissError) {
        return problemResponse(options.dismissError, { detail: "Proposal changed." });
      }
      return jsonResponse(setCurrent({ status: "dismissed", accept_allowed: false }));
    }
    if (method === "GET" && /^\/api\/v1\/remediations\/[^/]+\/pull-request$/.test(path)) {
      return problemResponse(404, { detail: "No pull request has been created for this remediation." });
    }

    throw new Error(`unexpected ${method} ${path}`);
  });

  vi.stubGlobal("fetch", fetchMock);
  return { calls, fetchMock };
}
