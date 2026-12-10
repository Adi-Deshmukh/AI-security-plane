"""Pydantic response schemas for the analytics overview endpoint."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel


class RangeOut(BaseModel):
    days: int
    start: dt.datetime
    end: dt.datetime


class PeriodTotalsOut(BaseModel):
    scans_completed: int
    scans_failed: int
    findings_new: int
    findings_fixed: int
    files_scanned: int
    # None when no completed scan has a duration in the period; never a stand-in 0.
    median_duration_seconds: float | None


class TotalsOut(BaseModel):
    current: PeriodTotalsOut
    previous: PeriodTotalsOut


class DailyBucketOut(BaseModel):
    date: dt.date
    scans: int
    new: int
    fixed: int
    reopened: int


class DurationPointOut(BaseModel):
    finished_at: dt.datetime
    duration_seconds: float
    mode: Literal["full", "incremental"]
    repository_full_name: str


class OutcomesOut(BaseModel):
    completed: int
    completed_with_errors: int
    failed: int
    cancelled: int


class HotspotRowOut(BaseModel):
    repository_id: uuid.UUID
    repository_full_name: str
    critical: int
    high: int
    medium: int
    low: int
    info: int
    total: int


class TopRuleOut(BaseModel):
    rule_id: str
    rule_name: str
    count: int


class HotspotsOut(BaseModel):
    rows: list[HotspotRowOut]
    top_rules: list[TopRuleOut]


class AiStatsOut(BaseModel):
    files_analyzed: int
    findings_reported: int
    findings_rejected: int
    hints_confirmed: int
    hints_rejected: int
    scans_without_ai: int


class RemediationStatsOut(BaseModel):
    passed: int
    failed: int
    not_applicable: int
    prs_opened: int
    prs_merged: int


class AnalyticsOverviewOut(BaseModel):
    range: RangeOut
    totals: TotalsOut
    daily: list[DailyBucketOut]
    duration_points: list[DurationPointOut]
    outcomes: OutcomesOut
    hotspots: HotspotsOut
    ai: AiStatsOut
    remediation: RemediationStatsOut
