import { vi } from "vitest";

import { CONFIGURED_OK, overview } from "@/components/dashboard/fixtures";
import type {
  GitHubRepositoryCandidateOut,
  GitHubTokenValidationOut,
  RepositoryOut,
} from "@/lib/api/repositories";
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
    last_synced_at: "2026-12-08T11:00:00Z",
    created_at: "2026-12-08T09:00:00Z",
    updated_at: "2026-12-08T11:00:00Z",
    ...overrides,
  };
}

export interface FakeRepoApiOptions {
  settings?: SettingsOverview;
  initialRepos?: RepositoryOut[];
  candidates?: GitHubRepositoryCandidateOut[];
  validationResult?: GitHubTokenValidationOut;
  availableErrorStatus?: number;
  /** Fields the fake sync endpoint records (e.g. a downgraded connection_status). */
  syncResult?: Partial<RepositoryOut>;
  /** Makes the fake sync endpoint answer with this problem instead. */
  syncError?: { status: number; detail: string };
}

export function fakeRepositoriesApi(options: FakeRepoApiOptions = {}) {
  const settings = options.settings ?? overview({ github: { kind: "github_pat", ...CONFIGURED_OK } });
  let repos: RepositoryOut[] = structuredClone(options.initialRepos ?? []);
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

    throw new Error(`unexpected ${method} ${path}`);
  });

  vi.stubGlobal("fetch", fetchMock);
  return { calls, getRepos: () => repos };
}
