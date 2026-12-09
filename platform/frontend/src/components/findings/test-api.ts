import { vi } from "vitest";

import { sampleRepo } from "@/components/repositories/test-api";
import type {
  FindingDetailOut,
  FindingOut,
  FindingSummaryOut,
} from "@/lib/api/findings";
import type { RemediationListOut } from "@/lib/api/remediations";
import type { RepositoryOut } from "@/lib/api/repositories";
import type { SettingsOverview } from "@/lib/api/settings";
import { jsonResponse, problemResponse } from "@/test-utils";

export function sampleFinding(overrides: Partial<FindingOut> = {}): FindingOut {
  return {
    id: "01970000-0000-7000-8000-000000000501",
    repository_id: "01970000-0000-7000-8000-000000000101",
    repository_full_name: "acme/payments-api",
    rule_id: "SEC-AWS-KEY",
    rule_name: "Hardcoded AWS Access Key",
    category: "secrets",
    cwe: "CWE-798",
    severity: "critical",
    scanner: "aiscp-pattern-rules",
    file_path: "src/config/aws.py",
    line: 14,
    end_line: 14,
    commit_sha: "abcdef1234567890abcdef1234567890abcdef12",
    status: "open",
    first_seen_at: "2026-12-08T10:00:00Z",
    last_seen_at: "2026-12-08T12:00:00Z",
    first_seen_scan_id: "01970000-0000-7000-8000-000000000201",
    last_seen_scan_id: "01970000-0000-7000-8000-000000000202",
    ...overrides,
  };
}

export function sampleFindingDetail(
  overrides: Partial<FindingDetailOut> & Record<string, unknown> = {},
): FindingDetailOut {
  const base = sampleFinding(overrides);
  return {
    ...base,
    evidence: 'AWS_ACCESS_KEY_ID = "AKIA[REDACTED]"',
    description: "Matches an AWS access key pattern.",
    remediation: "Move credentials to a secret manager.",
    source_url: `https://github.com/acme/payments-api/blob/${base.commit_sha}/${base.file_path}#L${base.line}`,
    ignored_reason: null,
    ignored_at: null,
    history: [
      {
        actor: "worker",
        from_status: null,
        to_status: "open",
        reason: null,
        scan_id: base.first_seen_scan_id,
        created_at: base.first_seen_at,
      },
    ],
    ...overrides,
  };
}

export interface FakeFindingsApiOptions {
  repositories?: RepositoryOut[];
  findings?: FindingOut[];
  total?: number;
  page?: number;
  pageSize?: number;
  details?: Record<string, FindingDetailOut & Record<string, unknown>>;
  summary?: FindingSummaryOut;
  listError?: { status: number; detail: string };
  ignoreError?: { status: number; detail: string };
  unignoreError?: { status: number; detail: string };
  /** The remediation card on the detail page fetches these; defaults keep it quiet. */
  remediations?: RemediationListOut;
  settings?: SettingsOverview;
}

const EMPTY_REMEDIATIONS: RemediationListOut = {
  current: null,
  history: [],
  attempts_used: 0,
  attempt_cap: 5,
  eligible: true,
};

const DEFAULT_SETTINGS: SettingsOverview = {
  ai_provider: null,
  ai_api_key: { kind: "ai_api_key", configured: false, status: null, updated_at: null },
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

export function fakeFindingsApi(options: FakeFindingsApiOptions = {}) {
  const repos = structuredClone(options.repositories ?? [sampleRepo()]);
  const listItems = structuredClone(options.findings ?? []);
  const details = structuredClone(options.details ?? {});
  const summary: FindingSummaryOut = options.summary ?? {
    open_by_severity: { critical: 0, high: 0, medium: 0, low: 0, info: 0 },
    by_status: {},
    repositories_with_open: 0,
  };

  const calls: Array<{ method: string; path: string; search: string; body: string }> = [];
  const writes: Array<{ method: string; path: string; body: string }> = [];

  const fetchMock = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    const path = url.pathname;
    const method = request.method.toUpperCase();
    const body = method === "GET" || method === "DELETE" ? "" : await request.text();
    calls.push({ method, path, search: url.search, body });

    if (method === "GET" && path === "/api/v1/repositories") {
      return jsonResponse({ items: repos, total: repos.length });
    }
    if (method === "GET" && path === "/api/v1/findings/summary") {
      return jsonResponse(summary);
    }
    if (method === "GET" && path === "/api/v1/settings") {
      return jsonResponse(options.settings ?? DEFAULT_SETTINGS);
    }
    if (method === "GET" && /^\/api\/v1\/findings\/[^/]+\/remediations$/.test(path)) {
      return jsonResponse(options.remediations ?? EMPTY_REMEDIATIONS);
    }
    if (method === "GET" && path === "/api/v1/findings") {
      if (options.listError) {
        return problemResponse(options.listError.status, { detail: options.listError.detail });
      }
      return jsonResponse({
        items: listItems,
        total: options.total ?? listItems.length,
        page: options.page ?? Number(url.searchParams.get("page") ?? "1"),
        page_size: options.pageSize ?? 25,
      });
    }
    const detailMatch = /^\/api\/v1\/findings\/([^/]+)$/.exec(path);
    if (detailMatch && method === "GET") {
      const id = detailMatch[1];
      const found = details[id];
      if (!found) return problemResponse(404, { detail: "Finding not found." });
      return jsonResponse(found);
    }
    const ignoreMatch = /^\/api\/v1\/findings\/([^/]+)\/ignore$/.exec(path);
    if (ignoreMatch && method === "POST") {
      writes.push({ method, path, body });
      if (options.ignoreError) {
        return problemResponse(options.ignoreError.status, { detail: options.ignoreError.detail });
      }
      const id = ignoreMatch[1];
      const parsed = JSON.parse(body || "{}") as { reason: string };
      const existing = details[id] ?? sampleFindingDetail({ id });
      const updated: FindingDetailOut = {
        ...existing,
        status: "ignored",
        ignored_reason: parsed.reason,
        ignored_at: "2026-12-08T13:00:00Z",
        history: [
          ...existing.history,
          {
            actor: "user",
            from_status: existing.status,
            to_status: "ignored",
            reason: parsed.reason,
            scan_id: null,
            created_at: "2026-12-08T13:00:00Z",
          },
        ],
      };
      details[id] = updated;
      return jsonResponse(updated);
    }
    const unignoreMatch = /^\/api\/v1\/findings\/([^/]+)\/unignore$/.exec(path);
    if (unignoreMatch && method === "POST") {
      writes.push({ method, path, body });
      if (options.unignoreError) {
        return problemResponse(options.unignoreError.status, {
          detail: options.unignoreError.detail,
        });
      }
      const id = unignoreMatch[1];
      const existing = details[id] ?? sampleFindingDetail({ id, status: "ignored" });
      const updated: FindingDetailOut = {
        ...existing,
        status: "open",
        ignored_reason: null,
        ignored_at: null,
        history: [
          ...existing.history,
          {
            actor: "user",
            from_status: "ignored",
            to_status: "open",
            reason: null,
            scan_id: null,
            created_at: "2026-12-08T13:05:00Z",
          },
        ],
      };
      details[id] = updated;
      return jsonResponse(updated);
    }

    throw new Error(`unexpected ${method} ${path}`);
  });

  vi.stubGlobal("fetch", fetchMock);
  return { calls, writes };
}
