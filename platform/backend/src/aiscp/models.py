"""Import every ORM model module so ``Base.metadata`` is complete (used by Alembic and tests)."""

from aiscp.audit import models as audit_models
from aiscp.core.base import Base
from aiscp.identity import models as identity_models
from aiscp.repositories import models as repository_models
from aiscp.settings import models as settings_models

__all__ = ["Base", "audit_models", "identity_models", "repository_models", "settings_models"]
