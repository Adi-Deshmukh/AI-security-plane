"""Phase 1 foundation schema.

Creates organizations, users, memberships, sessions, audit_events, credentials,
ai_provider_configs and scanning_preferences; seeds the single default organization; and makes
audit_events append-only with a trigger that rejects UPDATE and DELETE.

Written by hand and checked with ``alembic check`` against the ORM models. Contains no secrets
and no user rows. Enum-like columns are TEXT + named CHECK constraints (D-07); the value lists
are copied literally here (not imported from the models) so this migration stays frozen even if
the enums change later.

Revision ID: 0001
Revises:
Create Date: 2026-12-08
"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DEFAULT_ORGANIZATION_ID = uuid.UUID("01970000-0000-7000-8000-000000000001")

AUDIT_ACTIONS = (
    "auth.login.succeeded",
    "auth.login.failed",
    "auth.lockout",
    "auth.logout",
    "credential.set",
    "credential.replaced",
    "credential.removed",
    "ai_config.updated",
    "scanning_preferences.updated",
)


def _in_list(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _tz(name: str, *, nullable: bool = False, now: bool = False) -> sa.Column[object]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=nullable,
        server_default=sa.text("now()") if now else None,
    )


def _org_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["organization_id"],
        ["organizations.id"],
        name=op.f(f"fk_{table}_organization_id_organizations"),
    )


def _updated_by_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["updated_by"],
        ["users.id"],
        name=op.f(f"fk_{table}_updated_by_users"),
        ondelete="SET NULL",
    )


def upgrade() -> None:
    op.create_table(
        "organizations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        _tz("created_at", now=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organizations")),
    )

    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("failed_login_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        _tz("first_failed_at", nullable=True),
        _tz("locked_until", nullable=True),
        _tz("last_login_at", nullable=True),
        _tz("created_at", now=True),
        _tz("updated_at", now=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
    )
    op.create_index(op.f("uq_users_lower_email"), "users", [sa.text("lower(email)")], unique=True)

    op.create_table(
        "memberships",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        _tz("created_at", now=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_memberships")),
        _org_fk("memberships"),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_memberships_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "organization_id", "user_id", name=op.f("uq_memberships_organization_id_user_id")
        ),
        sa.CheckConstraint(_in_list("role", ["owner"]), name=op.f("ck_memberships_role")),
    )

    op.create_table(
        "sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        _tz("last_seen_at", now=True),
        _tz("idle_expires_at"),
        _tz("absolute_expires_at"),
        _tz("created_at", now=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sessions")),
        _org_fk("sessions"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_sessions_user_id_users"), ondelete="CASCADE"
        ),
        sa.UniqueConstraint("token_hash", name=op.f("uq_sessions_token_hash")),
        sa.CheckConstraint(
            "octet_length(token_hash) = 32", name=op.f("ck_sessions_token_hash_length")
        ),
    )
    op.create_index(op.f("ix_sessions_user_id"), "sessions", ["user_id"])

    op.create_table(
        "audit_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("target_type", sa.Text(), nullable=True),
        sa.Column("target_id", sa.Text(), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("request_id", sa.Text(), nullable=True),
        _tz("created_at", now=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_events")),
        _org_fk("audit_events"),
        sa.CheckConstraint(_in_list("action", AUDIT_ACTIONS), name=op.f("ck_audit_events_action")),
    )
    op.create_index(
        op.f("ix_audit_events_organization_id_created_at"),
        "audit_events",
        ["organization_id", sa.text("created_at DESC")],
    )

    op.create_table(
        "credentials",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("key_id", sa.Text(), nullable=False),
        sa.Column("nonce", sa.LargeBinary(), nullable=False),
        sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        _tz("created_at", now=True),
        _tz("updated_at", now=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_credentials")),
        _org_fk("credentials"),
        _updated_by_fk("credentials"),
        sa.UniqueConstraint(
            "organization_id", "kind", name=op.f("uq_credentials_organization_id_kind")
        ),
        sa.CheckConstraint(
            _in_list("kind", ["github_pat", "ai_api_key"]), name=op.f("ck_credentials_kind")
        ),
    )

    op.create_table(
        "ai_provider_configs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("base_url", sa.Text(), nullable=True),
        _tz("updated_at", now=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_provider_configs")),
        _org_fk("ai_provider_configs"),
        _updated_by_fk("ai_provider_configs"),
        sa.UniqueConstraint("organization_id", name=op.f("uq_ai_provider_configs_organization_id")),
        sa.CheckConstraint(
            _in_list("provider", ["openai", "anthropic", "gemini", "openai_compatible"]),
            name=op.f("ck_ai_provider_configs_provider"),
        ),
        sa.CheckConstraint(
            "provider <> 'openai_compatible' OR base_url IS NOT NULL",
            name=op.f("ck_ai_provider_configs_compatible_requires_base_url"),
        ),
    )

    op.create_table(
        "scanning_preferences",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("min_severity", sa.Text(), nullable=False),
        sa.Column("enabled_categories", postgresql.JSONB(), nullable=False),
        sa.Column("excluded_globs", postgresql.JSONB(), nullable=False),
        sa.Column("max_file_size_kb", sa.Integer(), nullable=False),
        _tz("updated_at", now=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scanning_preferences")),
        _org_fk("scanning_preferences"),
        _updated_by_fk("scanning_preferences"),
        sa.UniqueConstraint(
            "organization_id", name=op.f("uq_scanning_preferences_organization_id")
        ),
        sa.CheckConstraint(
            _in_list("min_severity", ["info", "low", "medium", "high", "critical"]),
            name=op.f("ck_scanning_preferences_min_severity"),
        ),
        sa.CheckConstraint(
            "max_file_size_kb BETWEEN 1 AND 10240",
            name=op.f("ck_scanning_preferences_max_file_size_kb_range"),
        ),
    )

    organizations = sa.table(
        "organizations", sa.column("id", sa.Uuid()), sa.column("name", sa.Text())
    )
    op.execute(organizations.insert().values(id=DEFAULT_ORGANIZATION_ID, name="Default"))

    op.execute(
        """
        CREATE FUNCTION audit_events_append_only() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_events is append-only: % is not allowed', TG_OP
                USING ERRCODE = 'insufficient_privilege';
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_events_append_only
        BEFORE UPDATE OR DELETE ON audit_events
        FOR EACH ROW EXECUTE FUNCTION audit_events_append_only()
        """
    )
    # Row triggers do not fire on TRUNCATE; block it with a statement-level trigger.
    op.execute(
        """
        CREATE TRIGGER audit_events_no_truncate
        BEFORE TRUNCATE ON audit_events
        FOR EACH STATEMENT EXECUTE FUNCTION audit_events_append_only()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS audit_events_no_truncate ON audit_events")
    op.execute("DROP TRIGGER IF EXISTS audit_events_append_only ON audit_events")
    op.execute("DROP FUNCTION IF EXISTS audit_events_append_only()")
    op.drop_table("scanning_preferences")
    op.drop_table("ai_provider_configs")
    op.drop_table("credentials")
    op.drop_index(op.f("ix_audit_events_organization_id_created_at"), table_name="audit_events")
    op.drop_table("audit_events")
    op.drop_index(op.f("ix_sessions_user_id"), table_name="sessions")
    op.drop_table("sessions")
    op.drop_table("memberships")
    op.drop_index(op.f("uq_users_lower_email"), table_name="users")
    op.drop_table("users")
    op.drop_table("organizations")
