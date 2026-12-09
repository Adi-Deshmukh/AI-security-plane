# Architecture Decisions

Architecture decisions are recorded as individual ADRs in [`docs/adr/`](adr/README.md).
The index there lists every decision with its status.

Current records:

- [0001 GitHub PAT instead of a GitHub App for the MVP](adr/0001-pat-instead-of-github-app.md)
- [0002 Secret encryption at rest and key management](adr/0002-secret-encryption-and-key-management.md)
- [0003 Server-side session authentication and CSRF model](adr/0003-session-auth-and-csrf.md)
- [0004 Synchronous SQLAlchemy 2.1 with psycopg 3](adr/0004-sync-sqlalchemy-psycopg3.md)
- [0005 Seeded organization and `Scope` for future multi-tenancy](adr/0005-seeded-organization-tenancy.md)
- [0006 PostgreSQL job queue (`FOR UPDATE SKIP LOCKED`) instead of Celery and Redis](adr/0006-postgres-job-queue.md)
- [0007 Hybrid, LLM-led scanner with deterministic secrets and grounding](adr/0007-llm-led-hybrid-scanner.md): the configured LLM analyzes source files and confirms or rejects regex hints; secrets stay regex-only and are masked before sending; every LLM finding is grounded against the file lines; the LLM can only add or confirm findings. Implemented, unverified against live providers until the operator self-test.
- [0008 AI remediation pipeline](adr/0008-ai-remediation-pipeline.md): parallel `RemediationQueue`, strict model output contract with a platform-built diff, deterministic patch guards, and a static re-scan whose threshold defaults to `low`; no sandbox validation (Docker sandbox is Planned, V2-08). Implemented, with browser evidence via a guarded test-only fake provider.

- [ADR 0009: Remediation pull requests and operator-triggered merge](adr/0009-remediation-pull-requests-and-operator-merge.md) (Accepted, 2026-12-09)
