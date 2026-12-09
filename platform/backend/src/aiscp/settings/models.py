"""Settings tables: encrypted credentials, AI provider config and scanning preferences.

Credentials hold only AES-GCM ciphertext; the plaintext secret never reaches the database.
"""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from aiscp.core.base import Base, TimestampMixin, sql_in_list, uuid_pk


class CredentialKind(StrEnum):
    GITHUB_PAT = "github_pat"
    AI_API_KEY = "ai_api_key"


class AIProvider(StrEnum):
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    GEMINI = "gemini"
    GROK = "grok"
    OPENAI_COMPATIBLE = "openai_compatible"


class Severity(StrEnum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


MAX_FILE_SIZE_KB_MIN = 1
MAX_FILE_SIZE_KB_MAX = 10240


def _updated_at() -> Mapped[datetime]:
    return mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


def _updated_by() -> Mapped[uuid.UUID | None]:
    return mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class Credential(TimestampMixin, Base):
    __tablename__ = "credentials"
    __table_args__ = (
        # One credential per kind per organization.
        UniqueConstraint("organization_id", "kind", name="uq_credentials_organization_id_kind"),
        CheckConstraint(sql_in_list("kind", [k.value for k in CredentialKind]), name="kind"),
    )

    id: Mapped[uuid_pk]
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    key_id: Mapped[str] = mapped_column(Text, nullable=False)
    nonce: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    updated_by: Mapped[uuid.UUID | None] = _updated_by()


class AIProviderConfig(Base):
    __tablename__ = "ai_provider_configs"
    __table_args__ = (
        CheckConstraint(sql_in_list("provider", [p.value for p in AIProvider]), name="provider"),
        CheckConstraint(
            f"provider <> '{AIProvider.OPENAI_COMPATIBLE.value}' OR base_url IS NOT NULL",
            name="compatible_requires_base_url",
        ),
    )

    id: Mapped[uuid_pk]
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id"), nullable=False, unique=True
    )
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    base_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = _updated_at()
    updated_by: Mapped[uuid.UUID | None] = _updated_by()


class ScanningPreferences(Base):
    __tablename__ = "scanning_preferences"
    __table_args__ = (
        CheckConstraint(
            sql_in_list("min_severity", [s.value for s in Severity]), name="min_severity"
        ),
        CheckConstraint(
            f"max_file_size_kb BETWEEN {MAX_FILE_SIZE_KB_MIN} AND {MAX_FILE_SIZE_KB_MAX}",
            name="max_file_size_kb_range",
        ),
    )

    id: Mapped[uuid_pk]
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id"), nullable=False, unique=True
    )
    min_severity: Mapped[str] = mapped_column(Text, nullable=False)
    enabled_categories: Mapped[list[Any]] = mapped_column(JSONB, nullable=False)
    excluded_globs: Mapped[list[Any]] = mapped_column(JSONB, nullable=False)
    max_file_size_kb: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[datetime] = _updated_at()
    updated_by: Mapped[uuid.UUID | None] = _updated_by()
