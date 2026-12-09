"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, unwrap } from "./client";
import { ApiError } from "./problem";
import type { components } from "./schema";

export type PullRequestOut = components["schemas"]["PullRequestOut"];

export function pullRequestKey(remediationId: string) {
  return ["remediations", remediationId, "pull-request"] as const;
}

/** GET returns 404 until a PR exists; that is an empty state, not an error. */
export function usePullRequest(remediationId: string) {
  return useQuery({
    queryKey: pullRequestKey(remediationId),
    queryFn: async (): Promise<PullRequestOut | null> => {
      try {
        return await unwrap(
          api.GET("/api/v1/remediations/{remediation_id}/pull-request", {
            params: { path: { remediation_id: remediationId } },
          }),
        );
      } catch (err) {
        if (err instanceof ApiError && err.status === 404) return null;
        throw err;
      }
    },
    enabled: Boolean(remediationId),
    // No PR yet: the worker opens it automatically (quick 261210-0z1), so keep checking.
    refetchInterval: (query) => (query.state.data === null ? 10_000 : false),
  });
}

function usePullRequestMutation(
  remediationId: string,
  path:
    | "/api/v1/remediations/{remediation_id}/pull-request"
    | "/api/v1/remediations/{remediation_id}/pull-request/merge"
    | "/api/v1/remediations/{remediation_id}/pull-request/refresh"
    | "/api/v1/remediations/{remediation_id}/pull-request/close",
) {
  const queryClient = useQueryClient();
  return useMutation({
    gcTime: 0,
    mutationFn: () =>
      unwrap(api.POST(path, { params: { path: { remediation_id: remediationId } } })),
    onSuccess: (data) => {
      queryClient.setQueryData(pullRequestKey(remediationId), data);
      if (data.status === "merged") {
        // A merge marks the finding fixed server-side: refresh finding lists, detail and counts.
        void queryClient.invalidateQueries({ queryKey: ["findings"] });
        void queryClient.invalidateQueries({ queryKey: ["repositories"] });
      }
    },
  });
}

export function useCreatePullRequest(remediationId: string) {
  return usePullRequestMutation(remediationId, "/api/v1/remediations/{remediation_id}/pull-request");
}

export function useMergePullRequest(remediationId: string) {
  return usePullRequestMutation(
    remediationId,
    "/api/v1/remediations/{remediation_id}/pull-request/merge",
  );
}

export function useRefreshPullRequest(remediationId: string) {
  return usePullRequestMutation(
    remediationId,
    "/api/v1/remediations/{remediation_id}/pull-request/refresh",
  );
}

/** The operator's "do not merge" decision (quick 261210-0z1); the platform never reopens it. */
export function useClosePullRequest(remediationId: string) {
  return usePullRequestMutation(
    remediationId,
    "/api/v1/remediations/{remediation_id}/pull-request/close",
  );
}

/** The API's problem ``detail`` is written for operators; fall back to a generic line. */
export function pullRequestErrorMessage(err: unknown, action: string): string {
  if (err instanceof ApiError && err.problem?.detail) return err.problem.detail;
  return `Couldn't ${action}. Try again; if it keeps failing, check the GitHub token in Settings.`;
}
