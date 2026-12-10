# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Primary: an individual developer or security-minded engineer who owns one or more GitHub repositories and wants security findings turned into reviewed fixes without hand-carrying each one. The MVP is single-user; the long-term audience is engineering and AppSec teams in organizations (multi-tenant control plane).

The public `/product` site serves evaluators: people deciding whether to connect a repository, usually technical, sceptical of AI tooling, and checking whether the product is honest about what it does.

## Product Purpose

AI Security Control Plane connects GitHub repositories, runs full and incremental (CI-triggered) security scans, normalises findings with evidence, asks a model to propose a fix, validates the proposal deterministically, and publishes a remediation pull request that only merges when the user clicks merge.

Success: a finding goes from detection to a validated, human-reviewed remediation pull request without the user trusting unverified AI output or exposing credentials.

## Positioning

A deterministic orchestrator owns every pipeline state transition; the model only proposes. The platform (never the model) builds the diff, runs validation, holds credentials, verifies the PR head SHA, and waits for a human before merging. Validation verdicts are PASSED, FAILED or NOT_APPLICABLE, and the product never reports success when nothing was validated.

## Operating Context

- GitHub token connection, repository discovery and sync.
- Full scans on demand; incremental scans triggered by a CI workflow on push.
- Findings carry severity, category (e.g. CWE), and cited lines; can be ignored with a reason.
- Single-file remediation proposals; platform-built diffs; scope guard + static re-scan validation.
- Remediation branch `aiscp/fix-…`, pull request, controlled merge with head-SHA check.

## Capabilities and Constraints

- Detection is pattern/rule-based today.
- Sandbox test execution is not always available: the verdict says NOT_APPLICABLE rather than PASSED.
- No pricing, customers, testimonials, benchmarks or compliance certifications exist.
- Stack is fixed: Next.js 16 App Router, React 19, TypeScript 6, Tailwind 4, shadcn/Base UI; three.js is already in use on the marketing site.

## Brand Commitments

- Product name on the site: "AI Security Plane".
- Voice: plain, precise, sceptical of hype; claims are scoped to what is implemented.
- User-confirmed (2026-12-10): marketing palette is neutral monochrome; colour is reserved for state (severity, verdicts).

## Evidence on Hand

- Real product surfaces (findings list, diff review, verdicts, PR publish) reproduced as mocks in `src/components/site/demo/`.
- OG image at `public/og/product.png`.
- Absent and must not be fabricated: customer logos, testimonials, metrics, pricing, certifications.

## Product Principles

1. The model proposes; deterministic checks and a human decide.
2. Never claim validation that did not happen.
3. Credentials never leave the platform.
4. Show the real interface, not illustrative fiction.

## Accessibility & Inclusion

WCAG 2.2 AA contrast; full keyboard access; all motion respects `prefers-reduced-motion`, with content fully visible without animation.
