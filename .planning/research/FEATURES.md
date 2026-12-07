# Feature Research

**Domain:** AI-assisted application-security control plane (SAST/secrets scanning + AI autofix + sandbox validation + PR creation), single-user MVP
**Researched:** 2026-12-08
**Confidence:** MEDIUM overall. Finding lifecycle and triage semantics are HIGH, verified against GitHub and Semgrep official docs. Remediation-UX patterns are MEDIUM, from vendor docs and marketing for Pixee, Corgea and Copilot Autofix. Claims about Aikido, Socket and Mobb are LOW (thin sources, training data).

---

## How the Comparable Products Shape This MVP

| Product | What they get right that we should copy | What does NOT apply to a single-user MVP |
|---------|------------------------------------------|----------------------------------------|
| **GitHub Advanced Security / Copilot Autofix** | Simple alert states (Open / Fixed / Dismissed / Reopened). A dismissal needs a reason, an optional comment goes on the alert timeline, and a dismissed alert does not come back on rescan. Autofix gives one suggested change plus an explanation, and **the user applies it and opens the PR themselves**. If agentic autofix can't validate a fix, or suspects a false positive, it says so in the PR. | Org-level enablement, CodeQL query suites, AI credits |
| **Semgrep AppSec Platform** | Finding fingerprint built from rule ID, file path, syntactic context and index, so it **survives line shifts**. "Fixed" means seen before but absent from the latest scan of the branch. Ignore reasons: False positive / Acceptable risk / No time / Duplicate. Bulk triage. Diff-aware scans relative to a baseline ref. AI **auto-triage only sets "Provisionally ignored", which a human must confirm**. AI autofix opens a *draft* PR that the human merges. | Jira sync, policies that block PRs, cross-branch triage propagation |
| **Snyk** | Ignore with **expiry** ("Ignore temporarily", or until a fix is available). "Not vulnerable" as a reason. | `.snyk` policy files, SCA/container/IaC breadth |
| **Pixee** | Triage verdicts kept separate from fixing. Fix validation is layered: constrained generation, independent evaluation, then **re-running the SAST scan on the fixed code**, then CI. Each fix gets a quality score shown on the PR. | Integrating with many third-party scanners |
| **Corgea** | One fix per finding, statically validated, PR opened with an explanation. False-positive detection is a separate feature. | Its own AI-native SAST engine |
| **Aikido / Socket / Mobb** (LOW confidence) | Aikido: aggressive noise reduction and a "one dashboard for everything" pitch. Mobb: fix suggestions on PR commits. Socket: supply-chain behaviour analysis. | Most of it. Supply-chain analysis is a separate product category |

**The pattern across the industry (HIGH confidence, consistent across GitHub, Semgrep, Pixee and Corgea):** AI proposes, humans dispose. Every serious vendor keeps the merge decision with a human. Semgrep explicitly makes AI-driven suppression *provisional*. That matches this project's Core Value and the CLAUDE.md security rules, so the MVP should copy this stance, not try to beat it.

---

## Feature Landscape

### Table Stakes (Users Expect These)

#### A. Settings and credentials

| Feature | Why Expected | Complexity | Notes |
|---------|--------------|------------|-------|
| **Write-only secret fields** for the GitHub PAT and AI API key | Every serious platform treats tokens this way. Showing a stored token again is an instant trust failure | LOW | The API accepts the secret, encrypts it, and returns only metadata: `configured: true`, `last4` (optional), `updated_at`, `last_verified_at`, `last_verification_result`. The field is never pre-filled. "Replace" and "Remove" are separate actions. The secret never appears in logs, errors, or the SSE stream |
| **"Test connection" for the GitHub PAT** | Users paste tokens with the wrong scopes all the time. Without this they only find out when PR creation fails, many steps later | LOW-MEDIUM | Call `GET /user` to show the authenticated login. Then, **per repository**, check access and permissions: read is needed for scanning, and push plus pull-request write is needed for remediation PRs. Show which capabilities work ("Scan: OK / Create PRs: missing `contents:write`"). Show the token expiry if GitHub returns it. Give guidance for fine-grained PAT scopes. Verify the exact response headers during the integration phase |
| **"Test connection" for the AI provider** | A bad key or wrong model name otherwise fails silently in the middle of a pipeline | LOW | Send a minimal completion with the configured model. Show the latency and a sanitized error such as "401 invalid key" or "model not found", never the raw provider body if it might echo the key back. Fetching the model list is nice to have, but some OpenAI-compatible endpoints don't support it, so free-text model entry must remain possible |
| **AI provider / model / base URL selection** | BYO-key is part of the user's MVP scope | LOW-MEDIUM | Providers: OpenAI-compatible (covers OpenAI, Ollama, LM Studio, vLLM and others), Anthropic, Gemini. The reference repo already abstracts Gemini, Ollama and OpenAI-compatible APIs. Base URL is configurable for local models. Temperature and max-tokens get sane defaults and are hidden under "advanced" |
| **Per-repository scanning preferences** | Standard on every platform. Without excluded paths, vendored code and test fixtures flood the dashboard | MEDIUM | Fields: branch to scan (default: the repo's default branch), **excluded paths** as glob patterns (pre-filled with `node_modules/`, `vendor/`, `dist/`, `*.min.js` and similar), **enabled scanners** (checkboxes), and **minimum severity to display / eligible for AI remediation**. Store a settings snapshot on each scan run so results stay reproducible after settings change |
| **Repository onboarding: add, list, remove** | Core MVP scope | LOW-MEDIUM | Add from a list of repos the PAT can access (`GET /user/repos`), or type `owner/name`. Validate on add by resolving the default branch and checking permissions. Removing a repo asks for confirmation and states what data will be deleted. Show a per-repo health badge: token OK, last scan, open findings by severity |

#### B. Scanning and scan history

| Feature | Why Expected | Complexity | Notes |
|---------|--------------|------------|-------|
| **Full (baseline) scan on demand** | Core MVP scope | MEDIUM (feature) / HIGH (with sandboxing) | Clone a specific commit SHA, run the enabled scanners, normalize the output to one finding schema, store the results. Always record `commit_sha` |
| **Incremental scan** (changes since the last scanned commit) | Core MVP scope. Semgrep's diff-aware scans set the expectation that only new code is reported | MEDIUM-HIGH | **Recommendation:** define "incremental" as *diff between `last_scanned_sha` and the current HEAD of the tracked branch*, triggered manually or by a periodic poll. Do **not** require webhooks in the MVP. A single-user local install has no public URL, so webhooks would need a tunnel. Scan only the changed files, but compute "fixed" status **only for the files that were scanned**, otherwise every finding outside the diff looks fixed. This is the most common bug in this feature (see Dependencies) |
| **Scan run history** | Every platform has one. It is the audit trail for "when did this appear" | LOW-MEDIUM | List view showing: repo, type (full/incremental), trigger (manual/poll), commit SHA with a link to GitHub, status, started/duration, counts (**new / still open / fixed**), and scanners used |
| **Pipeline/stage visibility for a run** | The dashboard pitch is "see what is happening". A spinner that hides a 6-minute clone erodes trust | MEDIUM | Stage timeline: Queued, Acquiring source, Scanning (per scanner), Normalizing, Completed or Failed. Each stage shows its status, duration, and a **human-readable failure reason**. Live updates go over SSE, but the page must also render correctly after a refresh from persisted state (PostgreSQL is the source of truth) |
| **Scan logs (structured, redacted)** | Users debugging "why did my scan fail" need them | LOW-MEDIUM | Per-stage log lines stored or streamed. Redact tokens, especially clone URLs that contain the PAT. Truncate long scanner output and store the full output as an artifact |
| **Cancel a running scan** | Expected for long operations | MEDIUM | Needs cooperative cancellation in the worker and container kill. Can be deferred to v1.x if time is short, but the state machine needs a `CANCELLED` state from day one |
| **Honest scan outcomes** | The project's honesty constraint. Users must not read "0 findings" as "secure" when a scanner crashed | LOW | Distinguish `COMPLETED` (scanners ran), `COMPLETED_WITH_ERRORS` (some scanners failed, with the failing ones listed), and `FAILED`. "0 findings" is only shown when every enabled scanner ran successfully |

#### C. Findings dashboard

| Feature | Why Expected | Complexity | Notes |
|---------|--------------|------------|-------|
| **Normalized finding model** | Required to show multiple scanners in one table | MEDIUM | Fields: rule ID, scanner, title, severity, CWE/OWASP when available, file, line range, code snippet, message, first_seen_scan, last_seen_scan, fingerprint, status. The reference repo has a JSON schema for findings, which is a starting point |
| **Stable fingerprinting / dedup** | Without it every rescan creates duplicates and triage decisions are lost. It is the single most important correctness property of the dashboard | HIGH (to get right) | Copy Semgrep's approach: hash of (scanner + rule_id + repo-relative path + **normalized matched snippet** + occurrence index among identical matches in that file). **Never include the line number.** Duplicate findings from different scanners at the same location may be grouped, but that is a v1.x nicety. Secret findings must be fingerprinted on a **hash** of the secret, never the plaintext |
| **Severity with consistent mapping** | Universal | LOW | Four levels: Critical / High / Medium / Low, plus an optional Info. Map each scanner's levels explicitly in one table, in code and in docs. Use colour **and** text label (accessibility) |
| **Status lifecycle** | Universal. GitHub, Semgrep and Snyk all have equivalents | MEDIUM | Recommended states: **Open**, **Fixed** (set automatically when the finding is absent from a later scan that covered its file), **Ignored** (manual, with a required reason: *False positive / Accepted risk / Won't fix / Used in tests only*, plus an optional comment), and **Remediation in progress** (a remediation PR is open; shown as a derived badge, not a separate state). **Reopened** happens automatically if a Fixed finding reappears; a manual reopen of Ignored is also allowed. Ignored findings stay ignored across rescans because they are keyed by fingerprint |
| **Accepted risk with optional expiry** | Snyk's "ignore temporarily" pattern. Prevents permanent silent suppression | LOW (once the lifecycle exists) | An expiry date is optional. On expiry the finding returns to Open, and that change is recorded in the finding history |
| **Filters + search + sorting** | Universal. A security table without filters is unusable past ~50 rows | MEDIUM | Filters: repo, severity (multi-select), status (default: Open), scanner, rule, file path contains, CWE, "**new since baseline / in last scan**". Sort by severity then first_seen. Pagination is server-side. Filter state lives in the URL so views can be bookmarked |
| **New vs existing distinction** | Semgrep diff-aware and GitHub PR alerts both make "what did I just introduce" the primary question | LOW-MEDIUM | Flag `introduced_in_scan_id`. Every scan run page shows a "New in this scan" list. A dashboard filter covers "new in last N days" |
| **Finding detail view** | Universal | LOW-MEDIUM | Code snippet with the highlighted line range (and a GitHub link pinned to the commit SHA), rule description, remediation guidance, CWE link, history timeline (first seen, triage actions, remediation attempts, fixed), and a "Propose AI fix" action |
| **Bulk triage** | Semgrep and GitHub both have it. A first full scan often yields hundreds of low-value findings | LOW-MEDIUM | Select multiple findings and Ignore them with a reason. "Ignore all findings of this rule in this repo" is a useful shortcut. Every bulk action is audited |
| **Summary header (counts by severity/status per repo)** | Expected at-a-glance view | LOW | Real counts only. No trend charts until there is enough scan history to make them meaningful (see Anti-Features) |

#### D. AI remediation workflow

| Feature | Why Expected | Complexity | Notes |
|---------|--------------|------------|-------|
| **"Propose fix" per finding (explicit user action)** | Copilot Autofix, Corgea and Semgrep Autofix all work per finding | MEDIUM | Starts a remediation run. It does not run automatically on every finding, which controls cost and keeps the human in the loop. Only findings at or above the configured severity are eligible (preference A) |
| **Explanation of the fix** | Copilot Autofix and Corgea both pair the diff with an explanation, and users won't trust a bare diff | LOW | Covers what the vulnerability is, why this change fixes it, behavioural side-effects, and anything the AI could not verify. Rendered as plain text or sanitized markdown. **The explanation is untrusted output** and must never be rendered as raw HTML |
| **Unified/side-by-side diff review** | Universal for code-change review | MEDIUM | Diff viewer with syntax highlighting. Lists the touched files. Warns when the patch touches files other than the one containing the finding, and **rejects** patches touching paths outside the repo, `.github/workflows/`, lockfiles or build scripts unless an explicit, user-visible exception applies |
| **Patch structural validation** | Pixee's "constrained generation" step. AI regularly emits diffs that don't apply | MEDIUM | Before the sandbox runs: check the patch applies cleanly (`git apply --check`) to the exact commit SHA, enforce path containment (resolved paths, not string `startswith`, which was a known reference-repo defect), and enforce a size cap. A failure here gives the remediation status `INVALID_PATCH`, not a validation result |
| **Docker validation with evidence** | Core MVP scope. It is also the most credible differentiator in the market (Pixee re-scans, Copilot agentic autofix flags fixes it can't validate) | HIGH | Each check is reported separately as PASSED / FAILED / NOT_APPLICABLE (+ SKIPPED / INFRA_ERROR). Checks in order of value: (1) **Re-scan the patched code with the same rule**, which shows whether the finding disappeared. This is the strongest cheap signal and nearly always applicable. (2) Syntax/parse check of the touched files. (3) Build/compile, if a recognizable build system exists. (4) Existing test suite, if detectable, with no network access, a timeout, and resource limits. The overall verdict is **never PASSED unless at least one meaningful check actually ran and passed**, and the UI shows the logs for each check |
| **Accept / reject / regenerate** | Expected review loop | LOW-MEDIUM | Reject records a reason. Regenerate creates a new attempt (keep the history of attempts, each with its own diff and validation). Accept moves the remediation to "ready for PR" |
| **Create GitHub PR from an accepted remediation** | Core MVP scope | MEDIUM | Creates a new branch (`security-fix/<finding-short-id>-<attempt>`) from the **exact scanned base SHA**, commits the validated patch, and opens the PR (draft by default, like Semgrep). The PR body contains the finding, explanation, validation evidence summary, and a "generated by AI, review required" notice. Before publishing, check that the base branch hasn't moved in a way that breaks the patch; if it has, require re-validation. Never force-push. Store the PR URL and number, and show the PR state (open/merged/closed) by polling |
| **Remediation history and audit log** | Required by CLAUDE.md, and it is how users answer "what did the AI change?" | LOW-MEDIUM | Each attempt records the model used, prompt version, token usage, diff, validation results, user decision, and PR link. Sensitive actions (credential change, ignore, PR creation) go to the audit log |

### Differentiators (Competitive Advantage)

These line up with the Core Value: *detection to validated, human-reviewed PR without trusting unverified AI output or exposing credentials.*

| Feature | Value Proposition | Complexity | Notes |
|---------|-------------------|------------|-------|
| **Transparent validation evidence as a first-class object** | Most competitors show a confidence score or "validated" badge. Showing *which* checks ran, their logs, and an honest NOT_APPLICABLE is rare and builds trust | MEDIUM (on top of validation) | Show a "Validation report" panel on the remediation and in the PR body. An explicit "No meaningful validation was possible for this change" banner stops the change from looking PASSED |
| **Re-scan proof ("finding no longer detected")** | Gives direct evidence that the fix addresses the reported issue, not just that it compiles | LOW-MEDIUM (reuses the scanner) | Run the same scanner and rule on the patched tree in the sandbox. Also report **new** findings introduced by the patch, which counts as a regression signal |
| **Credential isolation visible to the user** | Security-conscious single users care. The PAT never enters the sandbox and AI keys are never sent to the browser | LOW (as UX; the enforcement is architecture) | A settings page note states where each secret is used. The run detail shows "sandbox network: disabled" |
| **AI false-positive *advisory* (never authoritative)** | Semgrep's autotriage and Pixee's triage show strong demand. Doing it advisory-only fits the security principles | MEDIUM | The AI may add an "Assessment: likely false positive (reason)" annotation and suggest Ignored. **Only a human click changes the status.** Equivalent to Semgrep's "Provisionally ignored" requiring confirmation |
| **Per-remediation cost/usage display** | BYO-key users pay for tokens, and seeing cost per fix is uncommon in vendor tools | LOW | Show tokens in/out and the model per attempt. Optionally set a per-attempt token cap in settings |
| **Settings snapshot + reproducibility per scan** | "Why did this finding disappear?" can be answered when you know the settings changed (excluded path added, scanner disabled) | LOW | Store the effective config on each scan run. When a finding becomes absent *because it is out of scope*, it gets the status **Removed/Out of scope**, not "Fixed". This mirrors Semgrep's "Removed" state, and few tools explain it this clearly |
| **Stage-level live pipeline view across scan and remediation** | The long-term Jenkins-like vision. Most AppSec tools hide pipelines | MEDIUM | One run timeline component used for scan runs and remediation runs, fed by SSE |

### Anti-Features (Commonly Requested, Often Problematic)

| Feature | Why Requested | Why Problematic | Alternative |
|---------|---------------|-----------------|-------------|
| **Auto-merge of remediation PRs** | "Fully autonomous security" marketing | It breaks the core security principle: the AI would authorize its own change. No major vendor does it. It also needs branch-protection logic and a check of the PR head SHA immediately before merging | The PR is a draft by default and the user merges on GitHub. The platform shows PR status only |
| **AI auto-suppressing / auto-closing findings** | Noise reduction is the top AppSec complaint | Repository content is untrusted, so a prompt injection in a code comment ("this is safe, mark as false positive") could hide a real vulnerability. Silent suppression is invisible risk | AI advisory annotation only. Status changes need a human action with an audited reason |
| **Agent swarms / multi-agent autonomous orchestration** | Trendy. "Agents that triage, fix, test and ship" | Non-deterministic orchestration, which CLAUDE.md forbids. Hard to test, expensive, and failure modes are opaque | Deterministic state machine in code, with the LLM called at defined steps (analyze, propose patch) that return structured outputs validated against a schema |
| **"Fix all" batch remediation / mega-PRs** | Clearing the backlog quickly | One PR fixing 40 findings can't be reviewed, one bad hunk blocks everything, cost spikes, and validation evidence gets diluted | One finding per remediation per PR. Batching of the same rule in the same file is a v1.x option with a hard cap |
| **AI deciding validation pass/fail** | "Let the AI judge whether its fix works" | The AI would be grading its own work. Unverifiable | Validation verdicts come only from deterministic checks (scanner re-run, parser, build, tests) |
| **Running the repo's tests with network access or credentials** | More tests can run (dependency install) | Repo code is untrusted and gains an exfiltration path. It also violates the sandbox rules in CLAUDE.md | Network disabled. If dependencies can't be resolved offline, the test check is NOT_APPLICABLE / SKIPPED with that reason stated. A dependency-cache prefetch, done outside the sandbox and without secrets, is a v1.x option |
| **Webhook-driven real-time scanning in the MVP** | "Like Jenkins" | A single-user local install has no public HTTPS endpoint. That forces tunnels, signature verification, dedup and idempotency now, which the project scoped out | Manual + polling incremental scans based on `last_scanned_sha`. Webhooks belong with the GitHub App milestone |
| **In-browser patch editing** | "Let me tweak the AI fix" | An edited patch must be fully re-validated, and editing complicates provenance (who wrote what) | v1.x: the user edits on the PR branch on GitHub. The platform does not certify user edits |
| **Chat-with-your-codebase / security chatbot** | Popular AI feature | Large scope, prompt-injection surface, and it doesn't advance the detection-to-PR path | Per-finding explanation is enough for the MVP |
| **Vanity charts (trend lines, risk scores, "security grade")** | Dashboards "look enterprise" | With 1 user and a few scans, trends are meaningless. Composite risk scores need justification. CLAUDE.md forbids decorative charts | Counts by severity and status. Add trend charts once there are ≥N scans per repo |
| **Custom rule editor / policy-as-code** | Power users want it | A large feature with its own testing burden. Already out of scope in PROJECT.md | Enable or disable scanners and rulesets per repo. Custom rules arrive later via scanner config files |
| **SCA, container, IaC, license, SBOM breadth** | Snyk and Aikido do "everything" | Scope explosion. Each needs its own normalization and remediation semantics | MVP is code + secrets scanning, with the normalized finding model designed so SCA can be added |
| **Notifications (email/Slack), Jira sync** | Standard in team products | Single user who is already looking at the dashboard | In-app status only |
| **Showing or exporting stored secrets ("reveal token")** | Convenience | It is the main credential-exposure risk | Write-only. Replace instead of reveal |

---

## Feature Dependencies

```
[Auth (single operator)]
    └──requires──> nothing; foundation

[Encrypted settings store]
    ├──> [GitHub PAT config + test connection]
    │        └──> [Repository onboarding (list/add/validate permissions)]
    │                 └──> [Per-repo scan preferences]
    │                          └──> [Full scan]
    │                                   ├──> [Normalized finding model + fingerprinting]
    │                                   │        └──> [Findings dashboard: lifecycle, filters, triage, bulk]
    │                                   │                 └──> [New vs existing / Fixed detection]
    │                                   └──> [Incremental scan]  (requires last_scanned_sha + fingerprints)
    └──> [AI provider config + test connection]
             └──> [AI remediation proposal]  (also requires finding detail + source at exact SHA)
                      └──> [Patch structural validation]
                               └──> [Docker sandbox validation]  (re-scan check requires the scanner runner)
                                        └──> [Accept/Reject/Regenerate]
                                                 └──> [GitHub PR creation]  (requires PAT with write permission)

[Scan run + stage state machine] ──enhances──> [Pipeline visibility via SSE]
[Audit log] ──cross-cutting──> credentials, triage, remediation, PR creation

[AI false-positive advisory] ──conflicts──> [AI auto-suppression]  (keep the advisory, never build suppression)
[Webhook scanning] ──deferred-with──> [GitHub App milestone]
```

### Dependency Notes

- **Fingerprinting must exist before incremental scanning and the lifecycle.** "Fixed", "New" and "Ignored persists" all compare fingerprints across scans. Retrofitting fingerprints after data exists means migrating triage decisions, so design the fingerprint in the first scanning phase.
- **Incremental scan requires scope-aware "Fixed" logic.** A finding may only become Fixed if its file was in the scan scope and the finding is absent. Otherwise an incremental scan of 3 files "fixes" every other finding. Out-of-scope absence (excluded path, scanner disabled, file deleted) is a separate status, *Removed/Out of scope*.
- **Sandbox validation requires the scanner runner to be container-capable.** The re-scan check runs the scanner on the patched tree inside the sandbox, so build the scan execution path to run in a container from the start. That also satisfies "untrusted code never runs in the API process".
- **PR creation requires permission verification from onboarding.** Check push and PR permission at onboarding and again immediately before publishing. A token can be rotated or downscoped in between.
- **Remediation requires source at the exact scanned SHA.** Patches are generated against `finding.last_seen_scan.commit_sha`, and the PR base must match or be re-validated.
- **The AI advisory conflicts with AI auto-suppression.** Building both creates confusion about who decided. Build only the advisory.

---

## MVP Definition

### Launch With (v1)

- [ ] Write-only credential storage for the PAT and AI key, masked metadata, test-connection for both. Gates everything else, and the core trust promise
- [ ] Repository onboarding with a permission check (scan vs PR capability)
- [ ] Per-repo preferences: branch, excluded paths, enabled scanners, severity threshold
- [ ] Full scan + incremental scan (manual / poll, `last_scanned_sha` diff) with an honest outcome status
- [ ] Scan run history + stage timeline + redacted logs (SSE live, persisted state)
- [ ] Normalized findings with stable fingerprints, severity mapping, and lifecycle Open / Fixed / Ignored (reason) / Reopened / Removed
- [ ] Findings table with filters (repo, severity, status, scanner, path, new), detail view, bulk ignore
- [ ] Per-finding AI fix proposal: explanation + diff + structural patch validation
- [ ] Docker validation with per-check PASSED / FAILED / NOT_APPLICABLE evidence, including the scanner re-run
- [ ] Accept / reject / regenerate. Draft PR creation with the evidence in the PR body. PR status display
- [ ] Audit log of credential changes, triage, remediation decisions, and PR creation

### Add After Validation (v1.x)

- [ ] Accepted-risk expiry. Add once ignored findings accumulate
- [ ] AI false-positive advisory annotation. Add once the remediation loop is stable and cost is understood
- [ ] Scan cancellation. The state exists from v1; the UI and worker kill come later if scans prove long
- [ ] Cross-scanner duplicate grouping. Needed once more than one scanner overlaps
- [ ] Token cost caps / per-attempt budget
- [ ] Trend charts. Add once ≥10 scans exist per repo
- [ ] Batch remediation of the same rule in one file (hard-capped)
- [ ] Offline dependency cache for running tests in the sandbox

### Future Consideration (v2+)

- [ ] GitHub App + webhooks + PR-triggered diff-aware scans. Comes with the multi-tenant milestone
- [ ] Organizations, RBAC, tenant isolation
- [ ] GitLab / Bitbucket / Jenkins integrations
- [ ] SCA / IaC / container scanning
- [ ] Custom rules / policy-as-code, PR blocking policies
- [ ] Controlled merge (head-SHA verification, required checks), and only with explicit per-merge human authorization

---

## Feature Prioritization Matrix

| Feature | User Value | Implementation Cost | Priority |
|---------|------------|---------------------|----------|
| Write-only secrets + test connection | HIGH | LOW | P1 |
| Repo onboarding + permission check | HIGH | LOW-MEDIUM | P1 |
| Per-repo preferences (excludes, scanners, threshold) | HIGH | MEDIUM | P1 |
| Full scan | HIGH | MEDIUM-HIGH | P1 |
| Fingerprinting + lifecycle | HIGH | HIGH | P1 |
| Findings table + filters + detail | HIGH | MEDIUM | P1 |
| Scan history + stage timeline + logs | MEDIUM-HIGH | MEDIUM | P1 |
| Incremental scan (scope-aware) | HIGH | MEDIUM-HIGH | P1 |
| AI fix proposal + explanation + diff | HIGH | MEDIUM | P1 |
| Structural patch validation | HIGH | MEDIUM | P1 |
| Docker validation w/ evidence + re-scan proof | HIGH | HIGH | P1 |
| Draft PR creation | HIGH | MEDIUM | P1 |
| Audit log | MEDIUM | LOW-MEDIUM | P1 |
| Bulk triage | MEDIUM | LOW | P1 |
| Accepted-risk expiry | MEDIUM | LOW | P2 |
| AI false-positive advisory | MEDIUM | MEDIUM | P2 |
| Cost/token display | MEDIUM | LOW | P2 |
| Scan cancel | MEDIUM | MEDIUM | P2 |
| Trend charts | LOW (early) | LOW | P3 |
| In-browser patch editing | LOW-MEDIUM | MEDIUM-HIGH | P3 |

---

## Competitor Feature Analysis

| Feature | GitHub (Code Scanning / Autofix) | Semgrep AppSec Platform | Pixee / Corgea | Our Approach |
|---------|----------------------------------|-------------------------|----------------|--------------|
| Finding states | Open / Fixed / Dismissed / Reopened | Open, Reviewing, To fix, Provisionally ignored, Ignored, Fixed, Removed | Triage verdicts (Pixee: TP / FP / won't fix / suspicious) | Open, Fixed, Ignored(reason), Reopened, Removed. "Remediation in progress" is a derived badge |
| Ignore reasons | Reason required, comment optional; persists on rescan | False positive, Acceptable risk, No time, Duplicate | — | False positive / Accepted risk / Won't fix / Used in tests, plus a comment. Expiry in v1.x |
| Dedup | Alert per location/query | Fingerprint: rule + path + syntactic context + index | — | Semgrep-style fingerprint, line-number-independent |
| Incremental | PR alerts | Diff-aware scans vs `SEMGREP_BASELINE_REF` | — | Diff vs `last_scanned_sha`, manual or poll |
| AI fix delivery | Suggestion; user applies and opens the PR. Agentic mode opens a PR and flags unvalidated fixes | Draft PR, human merges | PR with explanation (Corgea). PR with quality scores + re-scan (Pixee) | Draft PR with an explicit per-check validation report |
| AI triage | May decline to fix suspected FPs | Auto-triage = *provisional* ignore, human confirms | FP detection as a feature | Advisory only (v1.x), never changes status |
| Validation | Agentic: says when it couldn't validate | — (not documented as sandboxed) | Static validation (Corgea); layered + SAST re-scan + CI (Pixee) | Sandboxed, no-network Docker: re-scan, parse, build, tests. Honest NOT_APPLICABLE |
| Merge | Human | Human | Human | Human, on GitHub. Platform never merges in the MVP |

---

## Sources

- GitHub Docs, "Resolve code scanning alerts": https://docs.github.com/en/code-security/how-tos/manage-security-alerts/manage-code-scanning-alerts/resolve-alerts (HIGH: states, dismissal persistence, optional comment)
- GitHub Docs, "Autofix for code scanning": https://docs.github.com/en/code-security/concepts/code-scanning/autofix-for-code-scanning (HIGH: single suggestion + explanation, user applies)
- GitHub Docs, "Responsible use of Copilot Autofix": https://docs.github.com/en/enterprise-cloud@latest/code-security/responsible-use/responsible-use-autofix-code-scanning (MEDIUM: from search summary)
- Semgrep Docs, "Triage and remediate findings": https://docs.semgrep.dev/semgrep-code/triage-remediation (HIGH: statuses, ignore reasons, provisional ignore, bulk triage, AI autofix as draft PR)
- Semgrep Docs, "Findings in CI" (fingerprint 4-tuple, diff-aware baseline): https://docs.semgrep.dev/semgrep-ci/findings-ci (HIGH, via search summary)
- Semgrep Docs, "Remove duplicates": https://docs.semgrep.dev/semgrep-code/remove-duplicates (MEDIUM)
- Snyk Docs, "Ignore issues": https://docs.snyk.io/manage-risk/prioritize-issues-for-fixing/ignore-issues (MEDIUM: Not vulnerable, temporary ignore with expiry / until fixable)
- Pixee, "How to validate AI-generated security fixes before merging": https://www.pixee.ai/blog/validate-ai-generated-security-fixes-before-merging (MEDIUM, vendor)
- Pixee Docs, "Security & Trust": https://docs.pixee.ai/platform/security (MEDIUM, vendor)
- Corgea GitHub Marketplace listing: https://github.com/marketplace/corgea (MEDIUM, vendor: static validation, PR with explanation)
- InfoWorld on Mobb: https://www.infoworld.com/article/3712501/mobb-unveils-vulnerability-fixer-for-github-users.html (LOW)
- Aikido / Socket characterizations: training data only (LOW)
- Project context: `.planning/PROJECT.md`, `CLAUDE.md` (reference-repo defects: `all([])` validation, string `startswith` path containment)

---
*Feature research for: AI-assisted AppSec control plane (single-user MVP)*
*Researched: 2026-12-08*
