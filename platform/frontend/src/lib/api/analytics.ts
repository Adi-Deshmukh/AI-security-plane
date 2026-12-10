"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { api, unwrap } from "./client";
import type { components } from "./schema";

type Schemas = components["schemas"];
export type AnalyticsOverviewOut = Schemas["AnalyticsOverviewOut"];
export type PeriodTotalsOut = Schemas["PeriodTotalsOut"];
export type DailyBucketOut = Schemas["DailyBucketOut"];
export type DurationPointOut = Schemas["DurationPointOut"];
export type HotspotRowOut = Schemas["HotspotRowOut"];
export type TopRuleOut = Schemas["TopRuleOut"];

export const ANALYTICS_DAYS = [30, 90, 180] as const;
export type AnalyticsDays = (typeof ANALYTICS_DAYS)[number];
export const DEFAULT_ANALYTICS_DAYS: AnalyticsDays = 90;

/** `?days=` -> one of 30/90/180; anything else falls back to 90. */
export function parseDays(raw: string | null): AnalyticsDays {
  const n = Number(raw);
  return (ANALYTICS_DAYS as readonly number[]).includes(n)
    ? (n as AnalyticsDays)
    : DEFAULT_ANALYTICS_DAYS;
}

export function analyticsKey(days: AnalyticsDays) {
  return ["analytics", "overview", days] as const;
}

export function useAnalyticsOverview(days: AnalyticsDays) {
  return useQuery({
    queryKey: analyticsKey(days),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/analytics/overview", { params: { query: { days } } }),
      ),
    placeholderData: keepPreviousData,
  });
}
