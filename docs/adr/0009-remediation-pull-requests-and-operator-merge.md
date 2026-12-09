# ADR 0009: Remediation pull requests and operator-triggered merge

- Status: Accepted (2026-12-09, quick task 261209-u41)
- Supersedes: the Phase 5 roadmap wording "the platform never merges; merging only on GitHub"

## Context

Accepted AI fixes (ADR 0008) had to reach the code base. The operator asked for a separate
branch per fix, a PR, and a **Merge** button in the dashboard that merges without conflicts and
then deletes the branch. CLAUDE.md allows a controlled merge only on explicit human
authorization, with head-SHA verification and no force pushes.

## Decision

1. **Publish** (`POST /remediations/{id}/pull-request`), allowed only for `accepted` fixes
   whose static checks contain no FAILED result and whose repo token is not known to be
   read-only:
   - creates branch `aiscp/fix-<finding8>-a<attempt>[-r<revision>]` from the *current*
     default-branch head;
   - re-applies the stored, reviewed diff to the file at that head
     (`remediation/patching.py`). When the blob is unchanged since the scan, the result must
     reproduce the reviewed `diff_sha256`. When the base moved, hunks are located by context,
     and the rebuilt diff must carry the identical ordered -/+ lines. Anything else is a 409
     `remediation_patch_conflict` (request a new fix);
   - commits only that file through the Contents API, guarded by the blob sha;
   - opens a ready-for-review PR. A draft cannot be merged. The PR body neutralises
     mentions and HTML in the AI text and states "Not sandbox-validated".
   - Retries reuse the existing branch and PR, and a row lock serialises clicks.
2. **Merge** (`POST .../merge`), only on an explicit operator click with a confirm dialog:
   - refuses (409 `remediation_pr_head_changed`) if the PR head is not the head the platform
     produced. Commits from anyone else are never merged unseen;
   - GitHub reports a conflict → the fix is rebuilt on the latest base as a new PR, the old
     PR is closed and its branch deleted, and the operator must review and press Merge again;
   - the branch is behind and protection requires it current → GitHub update-branch runs (a
     merge commit, never a force push) and the operator presses Merge again after checks;
   - otherwise the PR is squash-merged with `sha=<verified head>` and the branch is deleted.
3. **Refresh** (`POST .../refresh`, also run once when the panel shows an open PR): records
   merges and closes done on GitHub, and deletes the branch after a merge on GitHub.

All operations use the GitHub REST API. No clone and no repository code execution happen in
the API process. Audit actions: `remediation.pr_opened|pr_rebuilt|pr_merged|pr_closed`.
Table `remediation_pull_requests` (migration 0008).

## Consequences

- The PAT needs Contents and Pull requests write access (fine-grained) or `repo` (classic).
- The finding stays `open` after a merge until the next scan no longer detects it.
- Merging still respects GitHub branch protection: required reviews and checks surface as a
  409 with GitHub's message.
- Unverified: behaviour against a real GitHub repository. Tests use a stateful fake GitHub.

## Addendum: auto-accept and auto-publish (2026-12-09)

At the operator's request, the worker now auto-accepts a proposal and opens its PR
(`worker/auto_publish.py`, `AISCP_REMEDIATION_AUTO_PUBLISH`, default `true`), so the only
human step is reviewing and merging the PR.

- The decision is deterministic platform policy, never the model's. **Every** static check
  must be PASSED. A FAILED or NOT_APPLICABLE check (for example, an LLM-originated finding
  whose rule cannot be re-run) leaves the proposal `proposed` for manual accept.
- The accept and the PR are recorded with no human actor (`decided_by`/`created_by` NULL;
  audit `remediation.accepted` with `auto: true`).
- The human approval gate is the merge. A publish failure such as a patch conflict or a token
  without write access is logged; the fix stays accepted, and the operator can press
  "Create pull request".
- Trade-off: each scan can open up to `remediation_auto_max_per_scan` (25) PRs on GitHub
  without a prior human look. Disable the flag to restore the review-before-publish flow.
