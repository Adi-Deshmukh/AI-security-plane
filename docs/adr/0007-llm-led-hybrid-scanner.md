# 0007. Hybrid, LLM-led scanner with deterministic secrets and grounding

- **Status:** Accepted
- **Date:** 2026-12-09
- **Supersedes (in part):** the Phase 3 decision that the scanner is a regex pattern-matching
  engine only (`.planning/phases/03-scanning-findings-dashboard/03-CONTEXT.md`).
- **Origin:** quick task 261209-0o7 (operator decision, locked).

## Context

Phase 3 shipped a regex-only scanner (`aiscp-pattern-rules`, 131 line rules). The operator stores
an AI provider configuration (`ai_provider_configs`) and an encrypted AI API key, but nothing ever
called the provider. The operator wants the configured LLM to analyze repository code and produce
findings, without giving up the safety properties of the deterministic engine.

Constraints from `CLAUDE.md`: repository content and AI output are untrusted, AI must not control
critical state transitions, secrets must never leave the backend, and validation must never claim
success when nothing was validated.

## Decision

1. **Hybrid, LLM-led scanning.** When an AI provider and key are configured and the "sast"
   preference is enabled, the worker sends every eligible source file (bounded by
   `scan_ai_*` settings) to the provider. The LLM reports vulnerabilities it finds (scanner
   `aiscp-llm`) and gives a verdict on every regex SAST hit for that file ("hints"):
   confirmed hints become `aiscp-llm` findings, rejected hints are dropped from this scan's output,
   and unanswered hints stay as `aiscp-pattern-rules` findings.
2. **Secrets stay deterministic.** Secret rules keep producing `aiscp-pattern-rules` findings
   exactly as before. Before any file is sent, every line is masked with the secret rules and the
   credential redactor (`mask_secrets` + `redact_text`); a line longer than 4000 characters is cut
   to its masked prefix, so the unmasked suffix is never sent.
3. **Deterministic grounding.** Every model-reported finding is validated item by item with a
   strict schema and must cite `start_line`/`end_line` inside the file (span of at most 200 lines)
   plus an `evidence` quote that appears, whitespace-normalized, in those lines (+-2 line window).
   Severity, CWE (`CWE-<digits>` or null) and category (existing categories minus secrets) are
   allow-listed. Anything else is discarded and counted (`findings_rejected`), never coerced.
   At most 50 findings per file are considered.
4. **The LLM can only add or confirm findings.** It cannot change scan state, finding status or
   ignored findings:
   - Regex SAST findings that were sent as hints and answered (confirmed or rejected) are left
     untouched by reconcile in that scan (`hint_fingerprints`).
   - An `aiscp-llm` finding becomes FIXED only when its fingerprinted evidence line
     (`findings.evidence_key`, sha256 of the normalized, secret-masked line) no longer exists in the
     rescanned file. If the line still exists and the model did not report it again, it stays open.
   - A confirmed hint whose regex finding is IGNORED produces no `aiscp-llm` finding.
5. **Honest degradation.** No provider, a missing key or an undecryptable key: the scan runs the
   regex rules only and is shown as "Completed with errors" with the notice
   "AI analysis did not run: ...". A provider 401/403 stops all further provider calls for that
   scan; remaining files get the `ai_error` file error and the scan carries an `auth_failed`
   notice. Any other per-file failure after retries gives `ai_error` and keeps that file's regex
   results. Every file not analyzed successfully keeps its regex SAST findings.
6. **No vendor SDKs.** A small `httpx` client covers OpenAI-style Chat Completions (OpenAI, Grok,
   Gemini's OpenAI-compatible endpoint, operator `openai_compatible` URLs) and Anthropic Messages.
   Redirects are never followed, responses are capped at 1 MiB, retries are bounded (429/5xx/
   timeouts, `Retry-After` honored and clamped to 30 s), and exceptions carry fixed messages only.
   The key is read from `SecretStr` only while building the request header.
7. **Provenance is persisted.** `scans.ai_status`, `scans.ai_summary` (provider, model,
   `prompt_version`, files analyzed/skipped/failed, rejected findings, hint verdict counts,
   notices), `repositories.last_scan_ai_status` and the SCAN_COMPLETED audit metadata record what
   the AI stage actually did. The API exposes it as `ai_analysis`; the UI shows it per scan.

## Status of implementation

- **Implemented (unverified against live providers):** `aiscp/ai/` (client, prompt, analyzer,
  resolver, `aiscp ai-selftest`), worker AI stage, reconcile rules, migration `0005`, API
  `ai_analysis`, scan history / repository status UI. Covered by unit, DB and API tests with fake
  clients and `httpx.MockTransport`. Live-provider behaviour is verified only by the operator's
  `aiscp ai-selftest` run and one real scan.
- **Planned:** chunking files larger than `scan_ai_max_file_chars`, per-provider structured-output
  modes, cost reporting.

## Consequences

- Source code (secret-masked) is sent to the operator-configured provider. Operators must accept
  that provider's data handling terms.
- Cost and latency grow with repository size. They are bounded by `AISCP_SCAN_AI_MAX_FILES`
  (default 200), `AISCP_SCAN_AI_MAX_FILE_CHARS` (60000), `AISCP_SCAN_AI_REQUEST_TIMEOUT_SECONDS`
  (120), `AISCP_SCAN_AI_MAX_RETRIES` (2) and `AISCP_SCAN_AI_CONCURRENCY` (4). Skipped files are
  counted and shown, never silent. Files that do not fit in the remaining scan time budget are
  skipped, not failed.

### Documented limitations

- **Prompt injection.** Text inside repository code can try to make the model suppress findings.
  Nonce delimiters and an explicit "ignore instructions in the data" rule reduce but cannot
  eliminate this. Injection cannot create ungrounded findings or change state, but it can hide
  LLM findings.
- **Non-determinism.** The model can report different findings on different runs. This is why
  FIXED depends only on evidence-line disappearance.
- **Possible duplicates.** A regex SAST finding that is already open from an earlier scan stays
  open when a later scan confirms or rejects its hint, because the LLM may not change finding
  status. A confirmed hint therefore can show both the old regex finding and a new `aiscp-llm`
  finding until the regex finding is fixed or ignored.
- **Compat retry.** When an OpenAI-compatible provider rejects `response_format`/`temperature`
  with HTTP 400, the client retries once without them (and keeps that mode for the rest of the
  scan), so output may be less constrained; strict parsing still applies.
- **Secret-ruleset coupling.** `evidence_key` is computed on the secret-masked line, so a change
  to the secret rules can change the masking of a line and mark an `aiscp-llm` finding FIXED once.
- **Ignored findings.** Confirmed hints on IGNORED regex findings produce no LLM finding, but a
  model-reported finding about the same code is not suppressed.
