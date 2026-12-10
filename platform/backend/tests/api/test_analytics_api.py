"""API tests for GET /api/v1/analytics/overview."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

URL = "/api/v1/analytics/overview"


def test_default_range_is_90_days(logged_in_client: TestClient) -> None:
    resp = logged_in_client.get(URL)
    assert resp.status_code == 200
    body = resp.json()
    assert body["range"]["days"] == 90
    assert len(body["daily"]) == 90
    assert body["totals"]["current"]["median_duration_seconds"] is None


def test_30_day_range(logged_in_client: TestClient) -> None:
    resp = logged_in_client.get(URL, params={"days": "30"})
    assert resp.status_code == 200
    assert resp.json()["range"]["days"] == 30
    assert len(resp.json()["daily"]) == 30


@pytest.mark.parametrize("days", ["45", "abc", "0"])
def test_invalid_days_is_422_problem(logged_in_client: TestClient, days: str) -> None:
    resp = logged_in_client.get(URL, params={"days": days})
    assert resp.status_code == 422
    assert resp.headers["content-type"].startswith("application/problem+json")


def test_anonymous_is_401(client: TestClient) -> None:
    resp = client.get(URL)
    assert resp.status_code == 401
