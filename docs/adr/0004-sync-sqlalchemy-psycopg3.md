# 0004. Synchronous SQLAlchemy 2.1 with psycopg 3

- **Status:** Accepted
- **Date:** 2026-12-08

## Context

FastAPI supports both `async def` and plain `def` routes. SQLAlchemy 2.1 offers a sync ORM and
an asyncio extension. Future background workers (Celery, Linux containers) and CLI commands
must reuse the same service layer as the API.

Options considered:

1. Async ORM + asyncpg. asyncpg is async-only, so workers and Alembic would need a second
   driver. That means two engines, two URLs and two mental models.
2. Async ORM + psycopg 3 async. One driver, but every service becomes `async`, which is awkward
   to call from Celery tasks, the CLI and Alembic data migrations.
3. **Sync ORM + psycopg 3 with plain-`def` routes.** FastAPI runs these routes in its AnyIO
   threadpool (40 threads by default).

## Decision

Use option 3: SQLAlchemy 2.1 sync ORM (2.0-style `select()`, `DeclarativeBase`, `Mapped[]`)
with `psycopg[binary]` 3.3 (`postgresql+psycopg://`, SQLAlchemy 2.1's default PG driver).
Routes that touch the database are plain `def`. Services take a `Session` and never commit;
the request dependency (`get_db`) or the CLI's `session_scope` owns the transaction. `async`
is reserved for code that needs it (planned: SSE streams).

## Status of implementation

| Item | Status |
|------|--------|
| Sync engine/session factory, `get_db`, `session_scope` | Implemented |
| Alembic migrations with the same driver and naming convention | Implemented |
| Tests against real PostgreSQL 18 (`aiscp_test`, transaction rollback per test) | Implemented |
| SSE live updates (async, psycopg `LISTEN/NOTIFY` or polling) | Planned |
| Celery workers reusing the sync services | Planned |

## Consequences

- Positive: one driver for API, CLI, Alembic and future workers. No greenlet or lazy-load
  pitfalls. Services are trivially testable.
- Negative: each in-flight DB request occupies a threadpool thread. At single-user scale this
  is far below any limit.

## When to revisit

- Sustained concurrency approaching the threadpool size (hundreds of simultaneous DB-bound
  requests), or many long-lived DB-bound streaming connections.
- If profiling shows threadpool saturation, first tune the pool and threadpool size. Then
  consider async for the hot paths only, still on psycopg 3, so the driver stays the same.
