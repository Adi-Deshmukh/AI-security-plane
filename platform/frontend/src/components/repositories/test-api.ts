import { vi } from "vitest";

import { CONFIGURED_OK, overview } from "@/components/dashboard/fixtures";
import type {
  GitHubRepositoryCandidateOut,
  GitHubTokenValidationOut,
  RepositoryOut,
} from "@/lib/api/repositories";
import type {
  ScanAiAnalysisOut,
  ScanCountsOut,
  ScanDetailOut,
  ScanOut,
} from "@/lib/api/scans";
import type { SettingsOverview } from "@/lib/api/settings";
import { jsonResponse, problemResponse } from "@/test-utils";

export const SAMPLE_CANDIDATES: GitHubRepositoryCandidateOut[] = [
  {
    provider: "github",
    provider_repo_id: 1001,
    owner: "acme",
    name: "payments-api",
    full_name: "acme/payments-api",
    clone_url: "https://github.com/acme/payments-api.git",
    html_url: "https://github.com/acme/payments-api",
    default_branch: "main",
    is_private: true,
    can_read: true,
    can_write: true,
    already_added: false,
  },
  {
    provider: "github",
    provider_repo_id: 1002,
    owner: "acme",
    name: "docs-portal",
    full_name: "acme/docs-portal",
    clone_url: "https://github.com/acme/docs-portal.git",
    html_url: "https://github.com/acme/docs-portal",
    default_branch: "develop",
    is_private: false,
    can_read: true,
    can_write: false,
    already_added: false,
  },
];

export function sampleRepo(overrides: Partial<RepositoryOut> = {}): RepositoryOut {
  return {
    id: "01970000-0000-7000-8000-000000000101",
    provider: "github",
    provider_repo_id: 1001,
    owner: "acme",
    name: "payments-api",
    full_name: "acme/payments-api",
    clone_url: "https://github.com/acme/payments-api.git",
    html_url: "https://github.com/acme/payments-api",
    default_branch: "main",
    is_private: true,
    connection_status: "connected",
    can_read: true,
    can_write: true,
    last_commit: {
      sha: "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2",
      message: "fix: harden payment webhook",
      author: "Alice",
      committed_at: "2026-12-08T10:00:00Z",
    },
    last_scan_status: "not_scanned",
    last_scanned_at: null,
    last_scanned_sha: null,
    last_scan_ai_status: null,
    last_synced_at: "2026-12-08T11:00:00Z",
    ci_status: "not_installed",
    ci_error: null,
    ci_installed_at: null,
    ci_token_last4: null,
    created_at: "2026-12-08T09:00:00Z",
    updated_at: "2026-12-08T11:00:00Z",
    ...overrides,
  };
}

export function sampleScanCounts(overrides: Partial<ScanCountsOut> = {}): ScanCountsOut {
  return {
    critical: 1,
    high: 2,
    medium: 0,
    low: 0,
    info: 0,
    findings: 3,
    new: 3,
    fixed: 0,
    reopened: 0,
    removed: 0,
    files_scanned: 12,
    files_skipped: 0,
    error_count: 0,
    ...overrides,
  };
}

export function sampleAiAnalysis(
  overrides: Partial<ScanAiAnalysisOut> = {},
): ScanAiAnalysisOut {
  return {
    status: "ran",
    provider: "openai",
    model: "gpt-test",
    prompt_version: "2026-12-09.1",
    files_analyzed: 3,
    files_skipped: 0,
    files_failed: 0,
    findings_reported: 0,
    findings_rejected: 0,
    hints_confirmed: 0,
    hints_rejected: 0,
    hints_unanswered: 0,
    notices: [],
    ...overrides,
  };
}

export function sampleScan(overrides: Partial<ScanOut> = {}): ScanOut {
  return {
    id: "01970000-0000-7000-8000-000000000201",
    organization_id: "01970000-0000-7000-8000-000000000001",
    repository_id: "01970000-0000-7000-8000-000000000101",
    repository_full_name: "acme/payments-api",
    requested_mode: "full",
    mode: "full",
    status: "completed",
    requested_before_sha: null,
    requested_after_sha: null,
    before_sha: null,
    commit_sha: "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2",
    fallback_reason: null,
    failure_code: null,
    failure_reason: null,
    attempts: 1,
    max_attempts: 3,
    created_at: "2026-12-08T12:00:00Z",
    started_at: "2026-12-08T12:00:02Z",
    finished_at: "2026-12-08T12:00:08Z",
    requeued_at: null,
    cancel_requested_at: null,
    cancelled_by_email: null,
    duration_seconds: 6,
    scanner: "aiscp-pattern-rules",
    engine_version: "1.0.0",
    ruleset_hash: "h".repeat(64),
    counts: sampleScanCounts(),
    // Only completed scans carry AI provenance (the backend returns null otherwise).
    ai_analysis: (overrides.status ?? "completed") === "completed" ? sampleAiAnalysis() : null,
    ...overrides,
  } as ScanOut;
}

export function sampleScanDetail(overrides: Partial<ScanDetailOut> = {}): ScanDetailOut {
  const base = sampleScan(overrides);
  return {
    ...base,
    file_errors: [],
    ...overrides,
  };
}

export interface FakeRepoApiOptions {
  settings?: SettingsOverview;
  initialRepos?: RepositoryOut[];
  initialScans?: ScanOut[];
  scanDetails?: Record<string, ScanDetailOut>;
  scansNextBefore?: string | null;
  scansMorePages?: Record<string, { items: ScanOut[]; next_before: string | null }>;
  triggerCreated?: boolean;
  triggerError?: { status: number; detail: string };
  cancelStatus?: 200 | 202;
  cancelError?: { status: number; detail: string };
  candidates?: GitHubRepositoryCandidateOut[];
  validationResult?: GitHubTokenValidationOut;
  availableErrorStatus?: number;
  /** Fields the fake sync endpoint records (e.g. a downgraded connection_status). */
  syncResult?: Partial<RepositoryOut>;
  /** Makes the fake sync endpoint answer with this problem instead. */
  syncError?: { status: number; detail: string };
  /** Makes the fake CI install endpoint answer with this problem (and record ci_status=failed). */
  ciInstallError?: { status: number; detail: string; code: string };
}

export function fakeRepositoriesApi(options: FakeRepoApiOptions = {}) {
  const settings = options.settings ?? overview({ github: { kind: "github_pat", ...CONFIGURED_OK } });
  let repos: RepositoryOut[] = structuredClone(options.initialRepos ?? []);
  let scans: ScanOut[] = structuredClone(options.initialScans ?? []);
  const candidates = structuredClone(options.candidates ?? SAMPLE_CANDIDATES);
  const validationResult: GitHubTokenValidationOut = options.validationResult ?? {
    configured: true,
    decryptable: true,
    valid: true,
    status: "valid",
    login: "octocat",
    token_type: "fine_grained",
    expires_at: "2027-06-01T00:00:00Z",
    scopes: [],
    detail: null,
  };
  const calls: Array<{ method: string; path: string; query: string; body: string }> = [];

  const fetchMock = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    const path = url.pathname;
    const method = request.method.toUpperCase();
    const body = method === "GET" || method === "DELETE" ? "" : await request.text();
    calls.push({ method, path, query: url.search, body });

    if (method === "GET" && path === "/api/v1/settings") {
      return jsonResponse(settings);
    }
    if (method === "POST" && path === "/api/v1/repositories/github/validate") {
      return jsonResponse(validationResult);
    }
    if (method === "GET" && path === "/api/v1/repositories/github/available") {
      if (options.availableErrorStatus) {
        return problemResponse(options.availableErrorStatus, {
          detail: "GitHub rejected the configured token.",
        });
      }
      const q = (url.searchParams.get("q") ?? "").trim().toLowerCase();
      const existingIds = new Set(repos.map((r) => r.provider_repo_id));
      const filtered = candidates
        .filter((c) => !q || c.full_name.toLowerCase().includes(q))
        .map((c) => ({ ...c, already_added: existingIds.has(c.provider_repo_id) }));
      return jsonResponse({ items: filtered, total: filtered.length });
    }
    if (method === "GET" && path === "/api/v1/repositories") {
      const q = (url.searchParams.get("q") ?? "").trim().toLowerCase();
      const filtered = q
        ? repos.filter(
            (r) =>
              r.full_name.toLowerCase().includes(q) ||
              r.default_branch.toLowerCase().includes(q),
          )
        : repos;
      return jsonResponse({ items: filtered, total: filtered.length });
    }
    if (method === "POST" && path === "/api/v1/repositories") {
      const parsed = JSON.parse(body) as {
        provider_repo_id?: number;
        full_name?: string;
        clone_url?: string;
      };
      const match = candidates.find(
        (c) =>
          (parsed.provider_repo_id && c.provider_repo_id === parsed.provider_repo_id) ||
          (parsed.full_name && c.full_name.toLowerCase() === parsed.full_name.toLowerCase()) ||
          (parsed.clone_url && c.clone_url.toLowerCase() === parsed.clone_url.toLowerCase()),
      );
      if (!match) {
        return problemResponse(404, { detail: "Repository not found on GitHub." });
      }
      if (repos.some((r) => r.provider_repo_id === match.provider_repo_id)) {
        return problemResponse(409, { detail: "This repository is already connected." });
      }
      const created = sampleRepo({
        id: `01970000-0000-7000-8000-${String(match.provider_repo_id).padStart(12, "0")}`,
        provider_repo_id: match.provider_repo_id,
        owner: match.owner,
        name: match.name,
        full_name: match.full_name,
        clone_url: match.clone_url,
        html_url: match.html_url ?? null,
        default_branch: match.default_branch,
        is_private: match.is_private,
        can_read: match.can_read,
        can_write: match.can_write,
      });
      repos = [created, ...repos];
      return jsonResponse(created, 201);
    }
    const detailMatch = /^\/api\/v1\/repositories\/([^/]+)$/.exec(path);
    if (detailMatch) {
      const id = detailMatch[1];
      const existing = repos.find((r) => r.id === id);
      if (!existing) return problemResponse(404, { detail: "Repository not found." });
      if (method === "GET") return jsonResponse(existing);
      if (method === "DELETE") {
        repos = repos.filter((r) => r.id !== id);
        return new Response(null, { status: 204 });
      }
    }
    const ciMatch = /^\/api\/v1\/repositories\/([^/]+)\/ci\/install$/.exec(path);
    if (ciMatch && method === "POST") {
      const id = ciMatch[1];
      const existing = repos.find((r) => r.id === id);
      if (!existing) return problemResponse(404, { detail: "Repository not found." });
      if (options.ciInstallError) {
        const failed = { ...existing, ci_status: "failed" as const, ci_error: options.ciInstallError.code };
        repos = repos.map((r) => (r.id === id ? failed : r));
        return problemResponse(options.ciInstallError.status, {
          detail: options.ciInstallError.detail,
          code: options.ciInstallError.code,
        });
      }
      const wasInstalled = existing.ci_status === "installed";
      const installed: RepositoryOut = {
        ...existing,
        ci_status: "installed",
        ci_error: null,
        ci_installed_at: "2026-12-10T10:00:00Z",
        ci_token_last4: wasInstalled ? "wxyz" : "abcd",
      };
      repos = repos.map((r) => (r.id === id ? installed : r));
      return jsonResponse({ repository: installed, workflow: wasInstalled ? "unchanged" : "created" });
    }
    const syncMatch = /^\/api\/v1\/repositories\/([^/]+)\/sync$/.exec(path);
    if (syncMatch && method === "POST") {
      const id = syncMatch[1];
      const existing = repos.find((r) => r.id === id);
      if (!existing) return problemResponse(404, { detail: "Repository not found." });
      if (options.syncError) {
        return problemResponse(options.syncError.status, { detail: options.syncError.detail });
      }
      const updated = {
        ...existing,
        default_branch: "trunk",
        last_synced_at: "2026-12-08T12:30:00Z",
        ...options.syncResult,
      };
      repos = repos.map((r) => (r.id === id ? updated : r));
      return jsonResponse(updated);
    }
    const repoScansMatch = /^\/api\/v1\/repositories\/([^/]+)\/scans$/.exec(path);
    if (repoScansMatch) {
      const repoId = repoScansMatch[1];
      const existing = repos.find((r) => r.id === repoId);
      if (!existing) return problemResponse(404, { detail: "Repository not found." });
      if (method === "GET") {
        const before = url.searchParams.get("before");
        if (before && options.scansMorePages?.[before]) {
          return jsonResponse(options.scansMorePages[before]);
        }
        const items = scans.filter((s) => s.repository_id === repoId);
        return jsonResponse({ items, next_before: options.scansNextBefore ?? null });
      }
      if (method === "POST") {
        if (options.triggerError) {
          return problemResponse(options.triggerError.status, {
            detail: options.triggerError.detail,
          });
        }
        const parsed = JSON.parse(body || "{}") as { mode?: string };
        const createdFlag = options.triggerCreated ?? true;
        if (!createdFlag) {
          const existingActive =
            scans.find(
              (s) => s.repository_id === repoId && (s.status === "pending" || s.status === "running"),
            ) ??
            sampleScan({
              repository_id: repoId,
              repository_full_name: existing.full_name,
              status: "pending",
              mode: parsed.mode === "incremental" ? "incremental" : "full",
              requested_mode: parsed.mode === "incremental" ? "incremental" : "full",
              counts: null,
              finished_at: null,
              duration_seconds: null,
            });
          return jsonResponse({ scan: existingActive, created: false }, 200);
        }
        const newScan = sampleScan({
          id: `01970000-0000-7000-8000-${String(scans.length + 300).padStart(12, "0")}`,
          repository_id: repoId,
          repository_full_name: existing.full_name,
          requested_mode: parsed.mode === "incremental" ? "incremental" : "full",
          mode: null,
          status: "pending",
          commit_sha: null,
          started_at: null,
          finished_at: null,
          duration_seconds: null,
          counts: null,
        });
        scans = [newScan, ...scans];
        repos = repos.map((r) => (r.id === repoId ? { ...r, last_scan_status: "pending" } : r));
        return jsonResponse({ scan: newScan, created: true }, 201);
      }
    }
    const scanDetailMatch = /^\/api\/v1\/scans\/([^/]+)$/.exec(path);
    if (scanDetailMatch && method === "GET") {
      const scanId = scanDetailMatch[1];
      if (options.scanDetails?.[scanId]) {
        return jsonResponse(options.scanDetails[scanId]);
      }
      const found = scans.find((s) => s.id === scanId);
      if (!found) return problemResponse(404, { detail: "Scan not found." });
      return jsonResponse({ ...found, file_errors: [] });
    }
    const scanCancelMatch = /^\/api\/v1\/scans\/([^/]+)\/cancel$/.exec(path);
    if (scanCancelMatch && method === "POST") {
      const scanId = scanCancelMatch[1];
      if (options.cancelError) {
        return problemResponse(options.cancelError.status, { detail: options.cancelError.detail });
      }
      const found = scans.find((s) => s.id === scanId);
      if (!found) return problemResponse(404, { detail: "Scan not found." });
      const status =
        options.cancelStatus ?? (found.status === "running" ? 202 : 200);
      const updatedScan: ScanOut =
        status === 200
          ? {
              ...found,
              status: "cancelled",
              finished_at: "2026-12-08T12:05:00Z",
              cancelled_by_email: "admin@example.com",
              counts: null,
            }
          : {
              ...found,
              cancel_requested_at: "2026-12-08T12:04:00Z",
              cancelled_by_email: "admin@example.com",
            };
      scans = scans.map((s) => (s.id === scanId ? updatedScan : s));
      if (status === 200) {
        repos = repos.map((r) =>
          r.id === found.repository_id ? { ...r, last_scan_status: "cancelled" } : r,
        );
      }
      return jsonResponse(updatedScan, status);
    }

    throw new Error(`unexpected ${method} ${path}`);
  });

  vi.stubGlobal("fetch", fetchMock);
  return {
    calls,
    getRepos: () => repos,
    setRepos: (next: RepositoryOut[]) => {
      repos = next;
    },
    getScans: () => scans,
    setScans: (next: ScanOut[]) => {
      scans = next;
    },
  };
}
