# 0005. Seeded organization and `Scope` for future multi-tenancy

- **Status:** Accepted
- **Date:** 2026-12-08

## Context

The MVP is single-user, but the long-term product is a multi-tenant control plane with
organization- and project-level access control (`CLAUDE.md` §5). Adding `organization_id` to
every table later means a risky backfill migration, plus a hunt through every query for missing
tenant filters. Building full multi-tenancy now (sign-up, invitations, org switching) would be
premature.

## Decision

- A migration seeds **one hidden `organizations` row** with a fixed id
  (`aiscp.core.scope.DEFAULT_ORGANIZATION_ID`).
- `aiscp create-admin` creates the single user and a `memberships` row linking that user to the
  organization with role `owner`. The command refuses if a user already exists.
- Every tenant-owned table (memberships, sessions, credentials, AI provider config, scanning
  preferences, audit events) carries **`organization_id NOT NULL`** with a foreign key.
- Request handlers resolve a frozen **`Scope(organization_id, user_id)`** through a FastAPI
  dependency (`get_scope`) from the authenticated session's membership. Services take the
  `Scope` and filter every query by `scope.organization_id`, so the tenant filter lives in one
  place per service.
- Encryption AAD includes the `organization_id` (see [0002](0002-secret-encryption-and-key-management.md)),
  so a credential cannot be moved across tenants.
- The organization is invisible in the UI and the API. There is no org id in URLs.

## Status of implementation

| Item | Status |
|------|--------|
| Seeded organization, owner membership, `organization_id NOT NULL` on tenant tables | Implemented |
| `Scope` dependency and scoped service methods | Implemented |
| Multiple users, invitations, roles beyond `owner` | Planned |
| Multiple organizations, org switching, cross-tenant isolation tests with two tenants | Planned |
| Project-level access control | Planned |

## Consequences

- Positive: the schema and service signatures already have the shape multi-tenancy needs, and
  turning it on is mostly additive (new orgs, new memberships, authorization checks per role).
- Negative: there is a small amount of plumbing (`Scope` parameters, an extra column) with no
  user-visible benefit yet. Tenant isolation is enforced by convention in services; with only
  one tenant it cannot be tested end to end until a second organization can exist.
