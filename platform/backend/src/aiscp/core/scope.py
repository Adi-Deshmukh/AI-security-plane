"""Tenant scope carried through service calls.

The MVP has exactly one organization, seeded by migration 0001 with ``DEFAULT_ORGANIZATION_ID``.
Every tenant-owned query filters by ``Scope.organization_id`` so multi-tenancy can be enabled
later without rewriting data-access paths.
"""

import uuid
from dataclasses import dataclass
from typing import Final

DEFAULT_ORGANIZATION_ID: Final[uuid.UUID] = uuid.UUID("01970000-0000-7000-8000-000000000001")


@dataclass(frozen=True, slots=True)
class Scope:
    organization_id: uuid.UUID
    user_id: uuid.UUID
