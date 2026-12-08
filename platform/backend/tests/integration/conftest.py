"""Integration-test markers.

Shared DB fixtures live only in tests/fixtures_db.py (registered by the top-level conftest).
This file defines no DB fixtures and imports nothing from that module.
"""

from pathlib import Path

import pytest

_INTEGRATION_DIR = Path(__file__).resolve().parent


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    # The hook sees every collected item in the session, so filter to this package.
    for item in items:
        if item.path.resolve().is_relative_to(_INTEGRATION_DIR):
            item.add_marker(pytest.mark.db)


@pytest.fixture(autouse=True)
def _requires_migrated_database(migrated_database: str) -> None:
    """Every integration test runs against a locked, freshly migrated ``aiscp_test``."""
