# Phase 1 Discussion Log

**Mode:** `--auto`. All gray areas were selected, and each question took the recommended option. The user had already answered several questions earlier in the session; those are marked [user].

| Area | Question | Selected |
|---|---|---|
| Workspace | Where do the project, venv and env file live? | [user] Stay in OneDrive. Venv and real env file go outside OneDrive. |
| Infra | How is PostgreSQL provided? | [user] Docker Desktop with compose and `postgres:18`, bound to loopback. |
| Tenancy | Seed an organization now? | [user] Yes. The organization is hidden, with `organization_id` on tenant tables. |
| UI library | Which component system? | [user] shadcn/ui (Base UI). |
| Auth | How is the admin created? | [auto] A CLI that prompts for the password and refuses if a user already exists. |
| Auth | Session lifetime? | [auto] 12-hour idle timeout, 7-day absolute limit, server-side, HttpOnly + SameSite=Lax. |
| Auth | Lockout policy? | [auto] 5 failures within 15 minutes locks the account for 15 minutes, stored in the DB. |
| Secrets | Should any part of a stored secret be displayed? | [auto] No. Only metadata (configured, status, updated_at). |
| Secrets | Encryption scheme? | [auto] AES-256-GCM key ring with key_id and AAD. |
| AI config | Which providers? | [auto] openai, anthropic, gemini, openai_compatible. Free-text model. Validated base_url. |
| Scanning | Which preferences are configurable? | [auto] Minimum severity, scanner categories, excluded globs, max file size. |
| Connectivity | Test-connection in Phase 1? | [auto] No, deferred to Phase 2. |
| Visual | How much design work this phase? | [auto] Restrained shadcn neutral look. Full design direction deferred to Phase 3. |

## Deferred
- Test-connection buttons, the SSE smoke test, full design direction, and moving out of OneDrive.
