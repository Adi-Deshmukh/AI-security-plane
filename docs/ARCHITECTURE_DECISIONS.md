# Architecture Decisions

Architecture decisions are recorded as individual ADRs in [`docs/adr/`](adr/README.md).
The index there lists every decision with its status.

Current records (Phase 1, application foundation):

- [0001 GitHub PAT instead of a GitHub App for the MVP](adr/0001-pat-instead-of-github-app.md)
- [0002 Secret encryption at rest and key management](adr/0002-secret-encryption-and-key-management.md)
- [0003 Server-side session authentication and CSRF model](adr/0003-session-auth-and-csrf.md)
- [0004 Synchronous SQLAlchemy 2.1 with psycopg 3](adr/0004-sync-sqlalchemy-psycopg3.md)
- [0005 Seeded organization and `Scope` for future multi-tenancy](adr/0005-seeded-organization-tenancy.md)
