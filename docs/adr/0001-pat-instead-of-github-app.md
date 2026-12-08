# 0001. GitHub personal access token instead of a GitHub App for the MVP

- **Status:** Accepted
- **Date:** 2026-12-08
- **Deciders:** project owner (approved deviation), engineering
- **Deviation from:** `CLAUDE.md` §3 "Integrations: GitHub App initially"

## Context

`CLAUDE.md` §3 sets a GitHub App as the initial integration. A GitHub App gives short-lived
installation tokens, per-repository installation scopes, signed webhooks and a clean
organisation story. It also needs a public webhook endpoint, an app registration, a private key
to store and rotate, and an installation flow in the UI.

The MVP is a single-user application that runs on the operator's own machine
(`localhost:3000` / `127.0.0.1:8000`), with no public ingress. Phase 1 builds only the
foundation (auth, encrypted settings, dashboard shell). Repository access starts in Phase 2.

## Decision

For the MVP the operator supplies a **GitHub personal access token (PAT)** in Settings.

- The token is stored encrypted at rest (AES-256-GCM, see [0002](0002-secret-encryption-and-key-management.md))
  as the `github_pat` credential, and the API is write-only: no response ever returns it, nor
  any of its characters (D-21).
- Recommended token: a **fine-grained PAT** restricted to the selected repositories, with
  **Contents: read-only** and **Metadata: read-only**. **Pull requests: read and write** (and
  Contents write for remediation branches) are added only when the remediation-PR phase ships.
  Classic PATs with the broad `repo` scope are discouraged.
- The token is used only by backend services (Phase 2+). It is never passed into sandbox
  containers or to AI providers, and never logged (log redaction covers `ghp_` and
  `github_pat_` patterns).

## Status of implementation

| Item | Status |
|------|--------|
| Encrypted storage, write-only API, Settings UI for the PAT | Implemented (Phase 1) |
| Using the PAT to list/read repositories | Implemented (Phase 2) |
| "Test connection" button for the PAT | Implemented (Phase 2) |
| Webhooks / incremental scans on push and PR | Planned; requires a public endpoint or polling |
| GitHub App integration | Planned (post-MVP) |

## Consequences

- Positive: no public ingress, app registration or private-key management needed to start; the
  operator controls scope directly in GitHub.
- Negative: PATs are long-lived and user-bound. Actions appear as the user, not as a bot. No
  signed webhook deliveries (incremental scanning will need polling until the App exists).
  Rate limits are per user.
- Risk: an over-scoped classic PAT widens the blast radius of a backend compromise. This is
  mitigated by recommending fine-grained read-only tokens and by encryption at rest.

## Migration path

1. Add a `github_app` credential kind (app id, private key, installation id) alongside
   `github_pat`. The `credentials` table is already keyed by kind.
2. Put repository access behind one GitHub client interface, so services do not depend on the
   token type.
3. Add a webhook endpoint with signature verification and delivery-id deduplication (required
   by `CLAUDE.md` §5) once public ingress exists.
4. Deprecate the PAT path when the App covers every workflow; keep it as a documented fallback
   for air-gapped single-user installs if still useful.
