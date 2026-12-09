# Architecture Decision Records

Lightweight MADR-style records: Context, Decision, Status of implementation, Consequences.
Each ADR separates what is **Implemented** from what is **Planned**. A new ADR supersedes an
old one instead of rewriting it.

| ADR | Title | Status | Date |
|-----|-------|--------|------|
| [0001](0001-pat-instead-of-github-app.md) | GitHub PAT instead of a GitHub App for the MVP (approved deviation from `CLAUDE.md` §3) | Accepted | 2026-12-08 |
| [0002](0002-secret-encryption-and-key-management.md) | Secret encryption at rest and key management | Accepted | 2026-12-08 |
| [0003](0003-session-auth-and-csrf.md) | Server-side session authentication and CSRF model | Accepted | 2026-12-08 |
| [0004](0004-sync-sqlalchemy-psycopg3.md) | Synchronous SQLAlchemy 2.1 with psycopg 3 | Accepted | 2026-12-08 |
| [0005](0005-seeded-organization-tenancy.md) | Seeded organization and `Scope` for future multi-tenancy | Accepted | 2026-12-08 |
| [0006](0006-postgres-job-queue.md) | PostgreSQL job queue (`FOR UPDATE SKIP LOCKED`) instead of Celery and Redis | Accepted | 2026-12-08 |
| [0007](0007-llm-led-hybrid-scanner.md) | Hybrid, LLM-led scanner with deterministic secrets and grounding | Accepted | 2026-12-09 |
| [0008](0008-ai-remediation-pipeline.md) | AI remediation pipeline: deterministic guards, static re-scan, no sandbox | Accepted | 2026-12-09 |

To add one, copy the structure of an existing ADR, take the next number, and add it to this
table.
