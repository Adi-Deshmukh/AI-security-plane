"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, unwrap } from "./client";
import { ApiError } from "./problem";
import { isActiveScan, scanRefetchInterval } from "./scans";
import type { components } from "./schema";
import { SESSION_EXPIRED_COPY } from "./settings";

type Schemas = components["schemas"];
export type GitHubTokenValidationOut = Schemas["GitHubTokenValidationOut"];
export type GitHubRepositoryCandidateOut = Schemas["GitHubRepositoryCandidateOut"];
export type GitHubRepositoryListOut = Schemas["GitHubRepositoryListOut"];
export type RepositoryOut = Schemas["RepositoryOut"];
export type RepositoryListOut = Schemas["RepositoryListOut"];
export type RepositoryCommitOut = Schemas["RepositoryCommitOut"];
export type RepositoryCreate = Schemas["RepositoryCreate"];
export type ConnectionStatusName = RepositoryOut["connection_status"];
export type ScanStatusName = RepositoryOut["last_scan_status"];
export type CiStatusName = RepositoryOut["ci_status"];
export type CiInstallOut = Schemas["CiInstallOut"];

export const REPOSITORIES_KEY = ["repositories"] as const;
export const GITHUB_AVAILABLE_KEY = ["repositories", "github-available"] as const;

export function repositoryDetailKey(id: string) {
  return ["repositories", "detail", id] as const;
}

export function useRepositories(query?: string) {
  const trimmed = query?.trim() ?? "";
  return useQuery({
    queryKey: [...REPOSITORIES_KEY, trimmed],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/repositories", {
          params: { query: trimmed ? { q: trimmed } : undefined },
        }),
      ),
    refetchInterval: (q) =>
      scanRefetchInterval(q.state.data?.items.map((r) => ({ status: r.last_scan_status }))),
    refetchIntervalInBackground: false,
  });
}

export function useRepository(id: string) {
  return useQuery({
    queryKey: repositoryDetailKey(id),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/repositories/{repository_id}", {
          params: { path: { repository_id: id } },
        }),
      ),
    enabled: Boolean(id),
    refetchInterval: (q) => (isActiveScan(q.state.data?.last_scan_status) ? 2000 : false),
    refetchIntervalInBackground: false,
  });
}

export function useAvailableGitHubRepositories(enabled: boolean, query?: string) {
  const trimmed = query?.trim() ?? "";
  return useQuery({
    queryKey: [...GITHUB_AVAILABLE_KEY, trimmed],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/repositories/github/available", {
          params: { query: trimmed ? { q: trimmed } : undefined },
        }),
      ),
    enabled,
    retry: false,
  });
}

export function useValidateGitHubToken() {
  return useMutation({
    gcTime: 0,
    mutationFn: () => unwrap(api.POST("/api/v1/repositories/github/validate")),
  });
}

export function useAddRepository() {
  const queryClient = useQueryClient();
  return useMutation({
    gcTime: 0,
    mutationFn: (body: RepositoryCreate) =>
      unwrap(api.POST("/api/v1/repositories", { body })),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: REPOSITORIES_KEY });
      void queryClient.invalidateQueries({ queryKey: GITHUB_AVAILABLE_KEY });
    },
  });
}

export function useSyncRepository() {
  const queryClient = useQueryClient();
  return useMutation({
    gcTime: 0,
    mutationFn: (id: string) =>
      unwrap(
        api.POST("/api/v1/repositories/{repository_id}/sync", {
          params: { path: { repository_id: id } },
        }),
      ),
    onSuccess: (updated) => {
      void queryClient.invalidateQueries({ queryKey: REPOSITORIES_KEY });
      queryClient.setQueryData(repositoryDetailKey(updated.id), updated);
    },
  });
}

/** Install or reinstall the GitHub Actions push-scan trigger (quick 261210-1uq). */
export function useInstallCi() {
  const queryClient = useQueryClient();
  return useMutation({
    gcTime: 0,
    mutationFn: (id: string) =>
      unwrap(
        api.POST("/api/v1/repositories/{repository_id}/ci/install", {
          params: { path: { repository_id: id } },
        }),
      ),
    onSuccess: (result) => {
      void queryClient.invalidateQueries({ queryKey: REPOSITORIES_KEY });
      queryClient.setQueryData(repositoryDetailKey(result.repository.id), result.repository);
    },
    onError: (_error, id) => {
      // A failed install is recorded on the repository (ci_status=failed); refetch it.
      void queryClient.invalidateQueries({ queryKey: repositoryDetailKey(id) });
      void queryClient.invalidateQueries({ queryKey: REPOSITORIES_KEY });
    },
  });
}

export function useRemoveRepository() {
  const queryClient = useQueryClient();
  return useMutation({
    gcTime: 0,
    mutationFn: async (id: string) => {
      await unwrap(
        api.DELETE("/api/v1/repositories/{repository_id}", {
          params: { path: { repository_id: id } },
        }),
      );
    },
    onSuccess: (_data, id) => {
      void queryClient.invalidateQueries({ queryKey: REPOSITORIES_KEY });
      void queryClient.invalidateQueries({ queryKey: GITHUB_AVAILABLE_KEY });
      queryClient.removeQueries({ queryKey: repositoryDetailKey(id) });
    },
  });
}

const SYNC_FAILURE_COPY: Record<Exclude<ConnectionStatusName, "connected">, string> = {
  token_missing: "no GitHub token is configured. Save one in Settings.",
  token_invalid: "GitHub rejected the token (invalid or expired). Replace it in Settings.",
  access_denied: "GitHub denied access to this repository with the configured token.",
  not_found: "the repository was not found on GitHub (deleted, renamed or no longer visible).",
  error: "the stored GitHub token could not be used. Re-enter it in Settings.",
};

export type SyncOutcome = { ok: true; message: string } | { ok: false; message: string };

/**
 * A sync request can succeed (HTTP 200) while recording a failure state. Only a `connected`
 * result is reported as success (WR-10); every other status is named in plain words.
 */
export function syncOutcome(repo: Pick<RepositoryOut, "full_name" | "connection_status">): SyncOutcome {
  if (repo.connection_status === "connected") {
    return { ok: true, message: `Synced ${repo.full_name}.` };
  }
  return {
    ok: false,
    message: `Sync of ${repo.full_name} did not succeed: ${SYNC_FAILURE_COPY[repo.connection_status]}`,
  };
}

export function repositoryErrorMessage(error: unknown, fallback = "Operation failed."): string {
  if (error instanceof ApiError && error.status === 403 && error.problem?.type?.endsWith("origin-rejected")) {
    return SESSION_EXPIRED_COPY;
  }
  if (error instanceof ApiError) {
    const detail = error.problem?.detail;
    const requestId = error.requestId;
    if (typeof detail === "string" && detail.length > 0) {
      return requestId ? `${detail} (Request ${requestId})` : detail;
    }
  }
  return fallback;
}

const SEGMENT_RE = /^[A-Za-z0-9_.-]+$/;
const FULL_NAME_RE = /^([A-Za-z0-9_.-]+)\/([A-Za-z0-9_.-]+)$/;

export type ParsedManualRepo =
  | { ok: true; body: RepositoryCreate }
  | { ok: false; error: string };

/**
 * Validates either ``owner/repo`` or a canonical ``https://github.com/owner/repo[.git]`` URL
 * before sending it to the backend. Arbitrary schemes, hosts, or embedded credentials are rejected.
 */
export function parseManualRepositoryInput(raw: string): ParsedManualRepo {
  const trimmed = raw.trim();
  if (!trimmed) {
    return { ok: false, error: "Enter owner/repository or a GitHub HTTPS clone URL." };
  }
  if (/\s/.test(trimmed)) {
    return { ok: false, error: "Repository identifier must not contain whitespace." };
  }

  if (trimmed.includes("://") || trimmed.includes("@") || trimmed.startsWith("http:") || trimmed.startsWith("https:")) {
    let parsed: URL;
    try {
      parsed = new URL(trimmed);
    } catch {
      return { ok: false, error: "Enter a valid https://github.com/owner/repo.git URL." };
    }
    if (parsed.protocol !== "https:") {
      return { ok: false, error: "Clone URL must use https." };
    }
    if (parsed.hostname.toLowerCase() !== "github.com") {
      return { ok: false, error: "Clone URL host must be github.com." };
    }
    if (parsed.port !== "" || parsed.username !== "" || parsed.password !== "") {
      return { ok: false, error: "Clone URL must not contain credentials or a custom port." };
    }
    if (parsed.search !== "" || parsed.hash !== "") {
      return { ok: false, error: "Clone URL must not contain a query string or fragment." };
    }
    const cleanPath = parsed.pathname.replace(/\/+$/, "");
    const parts = cleanPath.split("/").filter(Boolean);
    if (parts.length !== 2) {
      return { ok: false, error: "Clone URL must point to https://github.com/owner/repo." };
    }
    const owner = parts[0];
    const repo = parts[1].endsWith(".git") ? parts[1].slice(0, -4) : parts[1];
    if (
      !owner ||
      !repo ||
      owner.includes("..") ||
      repo.includes("..") ||
      !SEGMENT_RE.test(owner) ||
      !SEGMENT_RE.test(repo)
    ) {
      return { ok: false, error: "Clone URL contains an invalid repository owner or name." };
    }
    return { ok: true, body: { provider: "github", clone_url: `https://github.com/${owner}/${repo}.git` } };
  }

  const match = FULL_NAME_RE.exec(trimmed);
  if (!match) {
    return { ok: false, error: "Enter owner/repository or a https://github.com/owner/repo URL." };
  }
  const [, owner, repo] = match;
  if (repo.endsWith(".git") || owner.includes("..") || repo.includes("..")) {
    return { ok: false, error: "Enter a valid owner/repository name." };
  }
  return { ok: true, body: { provider: "github", full_name: `${owner}/${repo}` } };
}
