# AI Security Control Plane — Project Instructions

## 1. Project Overview

AI Security Control Plane is a centralized, AI-powered application security platform that enables users and organizations to connect multiple source-code repositories and manage security scanning, vulnerability analysis, AI-assisted remediation, sandbox validation, and Git operations through one dashboard.

The long-term vision is to build a universal security orchestration platform with capabilities similar to Jenkins, combined with intelligent security analysis and automated remediation.

### Core Product Capabilities

1. User authentication and organization management.
2. Multiple project and repository management.
3. GitHub integration initially, with GitLab and other providers later.
4. Initial full repository security scanning.
5. Incremental scanning triggered by pushes and pull requests.
6. Security finding detection, classification and prioritization.
7. AI-powered security analysis.
8. Automated remediation suggestions and patch generation.
9. Isolated sandbox validation.
10. Automated remediation branch and pull-request creation.
11. Human approval before merging.
12. Live pipeline monitoring, logs, reports and audit history.

## 2. Repository Structure and Boundaries

The workspace contains three main areas.

### reference/

Contains my existing personal repositories:

- `reference/Pre-Prod-Orchestrator`
- `reference/Pre-prod-tester`

These repositories are reference implementations. Inspect them to identify reusable functionality.

Important:
- Do not blindly rewrite working components.
- Do not modify these repositories unless explicitly authorized.
- Do not treat external repository dependencies as owned functionality.
- Identify and remove dependencies on dis-craft repositories when planning migration.
- Do not use dis-craft repositories as implementation evidence.

### platform/

Contains the new AI Security Control Plane application.

All new product implementation should happen here.

### docs/

Contains product and engineering documentation.

Read relevant documentation before making architectural decisions.

Important documents:

- `SYSTEM_DESIGN_BLUEPRINT.docx`
- `PRODUCT_REQUIREMENTS.md`
- `TARGET_ARCHITECTURE.md`
- `SECURITY_THREAT_MODEL.md`
- `DATA_MODEL.md`
- `API_CONTRACTS.md`
- `IMPLEMENTATION_ROADMAP.md`
- `ARCHITECTURE_DECISIONS.md`

Some documents may not exist initially. Do not assume they exist. Generate them as the project progresses and after reviewing the existing implementation.

## 3. Architecture Principles

The initial architecture should follow a modular monolith with independently running background workers.

Avoid premature microservices.

### Backend

Preferred technologies:

- Python
- FastAPI
- PostgreSQL
- SQLAlchemy
- Alembic

### Frontend

Preferred technologies:

- Next.js
- React
- TypeScript
- Tailwind CSS

Evaluate component libraries before choosing one. Prefer a coherent design system over mixing multiple component libraries.

### Background Processing

Candidate technologies:

- Celery
- Redis

Use PostgreSQL as the source of truth for persistent application and pipeline state.

Redis should primarily support background job coordination and caching where justified.

### Integrations

- GitHub App initially.
- GitLab integration later.
- Jenkins and other CI/CD integrations in future milestones.

### Live Updates

Prefer Server-Sent Events initially for dashboard pipeline monitoring.

### Storage

- PostgreSQL for structured application data.
- Private object storage for scan reports, patches and large artifacts.

These are architectural defaults, not reasons to ignore better alternatives. Document significant deviations and their rationale.

## 4. Engineering Principles

- Write modular, maintainable and testable code.
- Separate business logic from API routes.
- Use clear interfaces between modules.
- Avoid unnecessary abstractions.
- Avoid giant source files.
- Prefer explicit types and schemas.
- Use dependency injection appropriately.
- Handle errors explicitly.
- Use structured logging.
- Implement proper configuration management.
- Keep dependencies justified and minimal.
- Never suppress errors merely to make tests pass.
- Never claim incomplete functionality is production-ready.

Prioritize correctness and reliability over implementation speed.

## 5. Security Requirements

Security is a core product requirement, not an optional feature.

### Authentication and Authorization

- Enforce authorization in the backend.
- Implement organization and project-level access controls.
- Enforce tenant isolation in every relevant data-access path.
- Follow least-privilege principles.
- Record sensitive operations in audit logs.

### GitHub Integration

- Verify webhook signatures.
- Implement webhook deduplication and idempotency.
- Securely store provider credentials.
- Never expose GitHub installation tokens to untrusted execution environments.
- Check repository permissions before performing Git operations.

### Sandbox Security

- Never execute untrusted repository code inside the API process.
- Use isolated, disposable execution environments.
- Apply CPU, memory and execution-time limits.
- Disable network access by default.
- Never mount Docker sockets into untrusted containers.
- Do not expose publishing credentials to sandbox workers.

### AI Security

- Treat repository content as untrusted input.
- Treat AI-generated patches as untrusted.
- Validate generated changes independently.
- Do not allow AI agents to authorize their own changes.
- Do not allow AI agents to directly control critical pipeline state transitions.
- Require explicit user approval before merging.

### Git Operations

- Never force-push.
- Verify the current PR head SHA before publishing or merging.
- Recheck mergeability and required checks.
- Handle merge conflicts explicitly.
- Never automatically merge without authorization.

## 6. Pipeline Engineering

The pipeline orchestrator must be deterministic.

AI agents are responsible for analysis and remediation suggestions, not authoritative workflow orchestration.

Expected high-level pipeline:

Repository Event
→ Webhook Validation
→ Event Deduplication
→ Pipeline Creation
→ Diff or Full Repository Acquisition
→ Security Scanning
→ Finding Normalization
→ AI Analysis
→ Remediation Proposal
→ Patch Generation
→ Sandbox Validation
→ User Review
→ Branch and Pull Request Creation
→ Approval
→ Controlled Merge

Every pipeline should have:

- Persistent state.
- Defined state transitions.
- Execution history.
- Structured logs.
- Failure reasons.
- Retry handling.
- Timeouts.
- Audit events.

Validation results must distinguish:

- PASSED
- FAILED
- NOT_APPLICABLE

Do not report a validation as successful if no meaningful validation actually occurred.

## 7. Existing Component Reuse

Investigate the existing personal repositories before implementing replacements.

Potentially reusable components include:

- Rule-based security scanner.
- LLM provider abstraction.
- AI remediation logic.
- Retry and fallback mechanisms.
- Docker sandbox validation.
- Git diff capture.
- Existing GitHub Actions integration.
- Jenkins integration.

Do not assume these components are production-ready.

Evaluate:
- Correctness.
- Test coverage.
- Maintainability.
- Security.
- Extensibility.
- Integration requirements.

Refactor or replace components only when justified.

## 8. Claude Code Workflow

Use installed skills intentionally.

### Primary Project Workflow

Use GSD as the source of truth for:

- Project initialization.
- Requirements.
- Milestones.
- Phase planning.
- Phase execution.
- Progress tracking.
- Verification.

### Engineering Discipline

Use Superpowers selectively for:

- Brainstorming.
- Test-driven development.
- Writing implementation plans.
- Systematic debugging.
- Code review.

Avoid running competing planning or execution workflows for the same task.

### Context Management

Use Context Mode to manage large terminal outputs and inspect context usage.

### Frontend Design

Use:
- Hallmark for design direction and theme exploration.
- UI/UX Pro Max for design research.
- 21st.dev for component discovery.
- Impeccable for design critique and refinement.
- Astryx only if selected after design-system evaluation.
- Emil Kowalski skills for interaction and animation quality.
- Unslop for visual and typography audits.

Do not invoke unrelated frontend skills during backend implementation.

### Skill Usage Rules

- Inspect skill instructions before relying on unfamiliar skills.
- Do not invoke every installed skill simultaneously.
- Prefer specialized skills only when the task requires them.
- Verify that a skill actually performed the advertised operation.
- Do not treat skill-generated output as automatically correct.

## 9. Development Workflow

For every significant feature:

1. Understand the requirement.
2. Inspect the existing implementation.
3. Identify dependencies and architectural impact.
4. Create an implementation plan.
5. Define acceptance criteria.
6. Write tests before implementation where practical.
7. Implement the smallest complete solution.
8. Run unit and integration tests.
9. Run linting and type checks.
10. Inspect the Git diff.
11. Review security implications.
12. Update documentation.

Do not implement multiple unrelated features in one task.

Do not mark a phase complete without verifying its acceptance criteria.

## 10. Testing Requirements

Use appropriate testing levels:

- Unit tests.
- Integration tests.
- API tests.
- Database tests.
- Webhook tests.
- Worker tests.
- Pipeline tests.
- Sandbox security tests.
- Frontend component tests.
- End-to-end tests.

Test failure conditions, not just successful execution.

Pay special attention to:

- Duplicate webhook events.
- Worker crashes.
- Job retries.
- Concurrent repository events.
- Stale GitHub PR references.
- Tenant isolation.
- Unauthorized operations.
- Malformed repository input.
- AI-generated invalid patches.
- Sandbox escape attempts.

Never use `|| true`, blanket exception handling or disabled assertions to hide failures.

## 11. Frontend Design Standards

The product should feel like a premium enterprise developer-security platform.

Priorities:

- Clear information hierarchy.
- High information density without clutter.
- Consistent typography.
- Reusable components.
- Accessible contrast.
- Responsive layouts.
- Meaningful empty states.
- Clear severity indicators.
- Functional filters and tables.
- Useful charts.
- Visible pipeline states.
- Clear remediation review workflows.

Avoid:

- Generic AI-generated dashboards.
- Excessive gradients.
- Decorative charts without meaningful data.
- Unnecessary animations.
- Excessive glassmorphism.
- Inconsistent component styles.
- Fake functionality.

Animation should communicate state or interaction.

## 12. Documentation Standards

Maintain documentation as the implementation evolves.

Update relevant documents when changing:

- Architecture.
- Database schema.
- API contracts.
- Pipeline state transitions.
- Security boundaries.
- Integration behavior.
- Deployment configuration.

Use Architecture Decision Records for significant architectural decisions.

Distinguish:

- Implemented.
- Partially implemented.
- Planned.
- Deprecated.
- Unverified.

Never document proposed functionality as completed functionality.

## 13. Git and Change Management

- Work on feature branches.
- Keep commits logically separated.
- Do not push changes without authorization.
- Do not modify unrelated files.
- Inspect `git diff` before committing.
- Never commit secrets, tokens or local environment files.
- Do not modify reference repositories without permission.

## 14. Communication and Decision Making

Act as a critical engineering collaborator.

Do not agree with every proposed design decision.

If an approach is unnecessarily complicated, insecure, inefficient or technically unsound, explain why and recommend an alternative.

For major decisions, explain:

1. The problem.
2. The available options.
3. The recommended approach.
4. Trade-offs.
5. Risks.
6. Implementation consequences.

Ask for approval before:
- Major architectural changes.
- Destructive operations.
- Replacing core technologies.
- Modifying reference repositories.
- Publishing or merging Git changes.
- Introducing significant external services.

Do not ask for approval for every minor implementation detail.

## 15. Definition of Done

A feature is not complete merely because code has been written.

It is complete only when:

- Requirements are satisfied.
- Implementation is integrated.
- Relevant tests pass.
- Failure cases are handled.
- Security implications are reviewed.
- Documentation is updated.
- No known critical defects remain.
- Actual verification results are reported.

The objective is to build a reliable, secure and extensible AI Security Control Plane, not simply to produce a large codebase.