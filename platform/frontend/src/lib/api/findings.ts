"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { type FindingFilters, toApiQuery } from "@/lib/findings-filters";

import { api, unwrap } from "./client";
import type { components } from "./schema";

type Schemas = components["schemas"];
export type FindingOut = Schemas["FindingOut"];
export type FindingListOut = Schemas["FindingListOut"];
export type FindingDetailOut = Schemas["FindingDetailOut"];
export type FindingHistoryOut = Schemas["FindingHistoryOut"];
export type FindingSummaryOut = Schemas["FindingSummaryOut"];
export type IgnoreFindingIn = Schemas["IgnoreFindingIn"];
export type UnignoreFindingIn = Schemas["UnignoreFindingIn"];

export const FINDINGS_KEY = ["findings"] as const;
export const FINDINGS_SUMMARY_KEY = ["findings", "summary"] as const;

export function findingDetailKey(id: string) {
  return ["findings", "detail", id] as const;
}

export function useFindings(filters: FindingFilters, pageSize = 25) {
  const query = toApiQuery(filters, pageSize);
  return useQuery({
    queryKey: [...FINDINGS_KEY, "list", query],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/findings", {
          params: { query },
        }),
      ),
    placeholderData: keepPreviousData,
  });
}

export function useFinding(id: string) {
  return useQuery({
    queryKey: findingDetailKey(id),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/findings/{finding_id}", {
          params: { path: { finding_id: id } },
        }),
      ),
    enabled: Boolean(id),
  });
}

export function useFindingsSummary() {
  return useQuery({
    queryKey: FINDINGS_SUMMARY_KEY,
    queryFn: () => unwrap(api.GET("/api/v1/findings/summary")),
  });
}

export function useIgnoreFinding(id: string) {
  const queryClient = useQueryClient();
  return useMutation({
    gcTime: 0,
    mutationFn: (body: IgnoreFindingIn) =>
      unwrap(
        api.POST("/api/v1/findings/{finding_id}/ignore", {
          params: { path: { finding_id: id } },
          body,
        }),
      ),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: FINDINGS_KEY });
    },
  });
}

export function useUnignoreFinding(id: string) {
  const queryClient = useQueryClient();
  return useMutation({
    gcTime: 0,
    mutationFn: (body?: UnignoreFindingIn) =>
      unwrap(
        api.POST("/api/v1/findings/{finding_id}/unignore", {
          params: { path: { finding_id: id } },
          body: body ?? {},
        }),
      ),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: FINDINGS_KEY });
    },
  });
}
