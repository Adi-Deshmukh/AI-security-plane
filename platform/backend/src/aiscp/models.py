"""Import every ORM model module so ``Base.metadata`` is complete (used by Alembic and tests)."""

from aiscp.audit import models as audit_models
from aiscp.core.base import Base
from aiscp.findings import models as finding_models
from aiscp.identity import models as identity_models
from aiscp.remediation import models as remediation_models
from aiscp.remediation import pr_models as remediation_pr_models
from aiscp.repositories import models as repository_models
from aiscp.scans import models as scan_models
from aiscp.settings import models as settings_models

__all__ = [
    "Base",
    "audit_models",
    "finding_models",
    "identity_models",
    "remediation_models",
    "remediation_pr_models",
    "repository_models",
    "scan_models",
    "settings_models",
]
