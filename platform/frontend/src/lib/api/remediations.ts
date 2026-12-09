"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, unwrap } from "./client";
import { findingDetailKey } from "./findings";
import { ApiError } from "./problem";
import type { components } from "./schema";

type Schemas = components["schemas"];
export type RemediationOut = Schemas["RemediationOut"];
export type RemediationListOut = Schemas["RemediationListOut"];
export type PatchCheckOut = Schemas["PatchCheckOut"];

export function remediationsKey(findingId: string) {
  return ["remediations", "finding", findingId] as const;
}

/** A remediation is active (pollable) only while the worker is still working on it. */
export function isActiveRemediation(status: string | null | undefined): boolean {
  return status === "queued" || status === "running";
}

/** Poll every 2 s only while the current attempt is active (same cadence as scans). */
export function remediationRefetchInterval(
  data: RemediationListOut | undefined,
): number | false {
  return data && isActiveRemediation(data.current?.status) ? 2000 : false;
}

/** True for the 409 problem the API returns when an attempt changed since it was loaded. */
export function isConflict(err: unknown): boolean {
  return err instanceof ApiError && err.status === 409;
}

function invalidateRemediationQueries(
  queryClient: ReturnType<typeof useQueryClient>,
  findingId: string,
): void {
  void queryClient.invalidateQueries({ queryKey: remediationsKey(findingId) });
  void queryClient.invalidateQueries({ queryKey: findingDetailKey(findingId) });
}

export function useRemediations(findingId: string) {
  return useQuery({
    queryKey: remediationsKey(findingId),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/findings/{finding_id}/remediations", {
          params: { path: { finding_id: findingId } },
        }),
      ),
    enabled: Boolean(findingId),
    refetchInterval: (query) => remediationRefetchInterval(query.state.data),
    refetchIntervalInBackground: false,
  });
}

export function useRequestRemediation(findingId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    gcTime: 0,
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/findings/{finding_id}/remediations", {
          params: { path: { finding_id: findingId } },
        }),
      ),
    onSettled: () => invalidateRemediationQueries(queryClient, findingId),
  });
}

export function useAcceptRemediation(findingId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    gcTime: 0,
    mutationFn: (remediationId: string) =>
      unwrap(
        api.POST("/api/v1/remediations/{remediation_id}/accept", {
          params: { path: { remediation_id: remediationId } },
        }),
      ),
    onSettled: () => invalidateRemediationQueries(queryClient, findingId),
  });
}

export function useDismissRemediation(findingId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    gcTime: 0,
    mutationFn: (remediationId: string) =>
      unwrap(
        api.POST("/api/v1/remediations/{remediation_id}/dismiss", {
          params: { path: { remediation_id: remediationId } },
        }),
      ),
    onSettled: () => invalidateRemediationQueries(queryClient, findingId),
  });
}
