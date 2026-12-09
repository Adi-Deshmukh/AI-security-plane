"""Unit tests for the DB-free ScanPipeline across full, incremental, fallback, and error paths."""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import time
import uuid
from pathlib import Path

import pytest
from pydantic import SecretStr

from aiscp.ai.client import CallBudget
from aiscp.ai.types import AiProviderRuntime, AiStatus, AiUnavailable
from aiscp.core.config import Settings, load_settings
from aiscp.gitsource.acquire import LocalRepository, TreeEntry
from aiscp.gitsource.source import CloneSource
from aiscp.scanner.engine import PatternRuleEngine
from aiscp.scanner.normalize import evidence_line_key
from aiscp.scanner.rules import default_ruleset
from aiscp.scanner.types import Deadline, FileError, FileScanResult, ScanAborted
from aiscp.scans.models import ScanFailureCode, ScanMode
from aiscp.scans.outcome import FALLBACK_REASONS
from aiscp.worker.pipeline import ScanInputs, ScanPipeline
from aiscp.worker.sources import PipelineFailure, RepositoryRef
from tests.unit.gitsource.conftest import _require_git, _run_git, make_repo

CANARY_AWS = "AKIACANARYTEST000001"


def _settings(valid_env: dict[str, str], workdir_root: Path) -> Settings:
    os.environ["AISCP_SCAN_WORKDIR_ROOT"] = str(workdir_root)
    return load_settings()


def _repo_ref(*, last_scanned_sha: str | None = None) -> RepositoryRef:
    return RepositoryRef(
        organization_id=uuid.UUID("01970000-0000-7000-8000-000000000001"),
        repository_id=uuid.UUID("01970000-0000-7000-8000-000000000222"),
        owner="acme",
        name="sample",
        clone_url="https://github.com/acme/sample.git",
        default_branch="main",
        can_read=True,
        last_scanned_sha=last_scanned_sha,
    )


def _deadline(*, expired: bool = False, stop: bool = False) -> Deadline:
    offset = -10.0 if expired else 60.0
    return Deadline(
        monotonic_deadline=time.monotonic() + offset,
        should_stop=lambda: stop,
    )


def _make_special_fixture(tmp_path: Path) -> tuple[Path, str]:
    work = tmp_path / "fixture_work"
    bare = tmp_path / "fixture.git"
    work.mkdir(parents=True)
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "COMSPEC"}
    }
    env.update(
        {
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "T",
            "GIT_AUTHOR_EMAIL": "t@example.invalid",
            "GIT_COMMITTER_NAME": "T",
            "GIT_COMMITTER_EMAIL": "t@example.invalid",
        }
    )
    _run_git(["init", "-q", "-b", "main"], cwd=work, env=env)
    (work / "app.py").write_bytes(b'cursor.execute(f"SELECT * FROM users WHERE id = {uid}")\n')
    (work / "config.py").write_bytes(f'AWS_KEY = "{CANARY_AWS}"\n'.encode())
    (work / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
    (work / "big.txt").write_bytes(b"A" * 5000)
    (work / "vendor").mkdir()
    (work / "vendor" / "x.py").write_bytes(b"eval(vendor_expr)\n")
    _run_git(["add", "-A"], cwd=work, env=env)

    git_bin = _require_git()
    sym_oid = (
        subprocess.check_output(  # noqa: S603
            [git_bin, "hash-object", "-w", "--stdin"],
            input=b"app.py",
            cwd=work,
            env=env,
        )
        .decode("ascii")
        .strip()
    )
    _run_git(
        ["update-index", "--add", "--cacheinfo", f"120000,{sym_oid},link"],
        cwd=work,
        env=env,
    )
    _run_git(["commit", "-q", "-m", "initial"], cwd=work, env=env)
    sha = _run_git(["rev-parse", "HEAD"], cwd=work, env=env)
    _run_git(["clone", "--bare", "-q", str(work), str(bare)], cwd=tmp_path, env=env)
    return bare, sha


def test_full_scan_filters_files_masks_secrets_and_cleans_workspace(
    tmp_path: Path,
    valid_env: dict[str, str],
) -> None:
    workdir_root = tmp_path / "workdir"
    workdir_root.mkdir()
    settings = _settings(valid_env, workdir_root)
    bare, head_sha = _make_special_fixture(tmp_path)
    source = CloneSource.local_fixture(bare)

    inputs = ScanInputs(
        repo=_repo_ref(),
        requested_mode=ScanMode.FULL,
        requested_before_sha=None,
        requested_after_sha=None,
        min_severity="low",
        enabled_categories=frozenset({"sast", "secrets"}),
        excluded_globs=("vendor/**",),
        max_file_size_bytes=1024,
    )
    outcome = ScanPipeline(settings).execute(inputs, source, _deadline())

    assert outcome.effective_mode == ScanMode.FULL
    assert outcome.commit_sha == head_sha
    assert outcome.fallback_reason is None
    assert outcome.tree_paths == frozenset(
        {"app.py", "config.py", "logo.png", "big.txt", "vendor/x.py"}
    )
    assert outcome.scanned_paths == frozenset({"app.py", "config.py"})
    assert (
        outcome.files_skipped == 4
    )  # logo.png (binary), big.txt (too_large), vendor/x.py (excluded), link (symlink)

    finding_paths = {f.file_path for f in outcome.findings}
    assert finding_paths == {"app.py", "config.py"}
    assert CANARY_AWS not in repr(outcome)
    assert "CANARYTEST" not in repr(outcome)
    assert list(workdir_root.iterdir()) == []


def test_full_scan_pinned_older_sha_and_category_filtering(
    tmp_path: Path,
    valid_env: dict[str, str],
) -> None:
    workdir_root = tmp_path / "workdir"
    workdir_root.mkdir()
    settings = _settings(valid_env, workdir_root)
    bare, shas = make_repo(
        tmp_path,
        [
            {"app.py": "eval(user_expr)\n", "notes.md": "hello\n"},
            {"app.py": f'AWS = "{CANARY_AWS}"\n', "notes.md": "still harmless\n"},
        ],
    )
    source = CloneSource.local_fixture(bare)
    pipeline = ScanPipeline(settings)

    # Pinned to commit 1
    out1 = pipeline.execute(
        ScanInputs(
            repo=_repo_ref(),
            requested_mode=ScanMode.FULL,
            requested_before_sha=None,
            requested_after_sha=shas[0],
            min_severity="low",
            enabled_categories=frozenset({"sast", "secrets"}),
            excluded_globs=(),
            max_file_size_bytes=4096,
        ),
        source,
        _deadline(),
    )
    assert out1.commit_sha == shas[0]
    assert {f.rule_id for f in out1.findings} == {"INJ-EVAL-PY"}

    # Only secrets enabled on commit 2; notes.md gets wildcard secret scan cleanly.
    out2 = pipeline.execute(
        ScanInputs(
            repo=_repo_ref(),
            requested_mode=ScanMode.FULL,
            requested_before_sha=None,
            requested_after_sha=None,
            min_severity="low",
            enabled_categories=frozenset({"secrets"}),
            excluded_globs=(),
            max_file_size_bytes=4096,
        ),
        source,
        _deadline(),
    )
    assert out2.commit_sha == shas[1]
    assert {f.rule_id for f in out2.findings} == {"SEC-AWS-KEY"}
    assert "INJ-EVAL-PY" not in out2.active_rule_ids
    assert CANARY_AWS not in repr(out2)


def test_incremental_scan_and_fallbacks(
    tmp_path: Path,
    valid_env: dict[str, str],
) -> None:
    workdir_root = tmp_path / "workdir"
    workdir_root.mkdir()
    settings = _settings(valid_env, workdir_root)
    bare, shas = make_repo(
        tmp_path,
        [
            {"stay.py": "x = 1\n", "app.py": "x = 1\n", "config.py": f'K = "{CANARY_AWS}"\n'},
            {"app.py": "eval(user_expr)\n"},
            {"config.py": None, "new.py": "import pickle\npickle.loads(d)\n"},
        ],
    )
    source = CloneSource.local_fixture(bare)
    pipeline = ScanPipeline(settings)

    def run_inc(
        *,
        before: str | None = None,
        after: str | None = None,
        last_scanned: str | None = None,
    ) -> object:
        return pipeline.execute(
            ScanInputs(
                repo=_repo_ref(last_scanned_sha=last_scanned),
                requested_mode=ScanMode.INCREMENTAL,
                requested_before_sha=before,
                requested_after_sha=after,
                min_severity="low",
                enabled_categories=frozenset({"sast", "secrets"}),
                excluded_globs=(),
                max_file_size_bytes=4096,
            ),
            source,
            _deadline(),
        )

    # Incremental commit 1 -> commit 3
    inc = run_inc(before=shas[0], after=shas[2])
    assert inc.effective_mode == ScanMode.INCREMENTAL  # type: ignore[attr-defined]
    assert inc.scanned_paths == frozenset({"app.py", "new.py"})  # type: ignore[attr-defined]
    assert inc.deleted_paths == frozenset({"config.py"})  # type: ignore[attr-defined]
    assert inc.tree_paths is None  # type: ignore[attr-defined]

    # Same before == after -> no-op incremental
    noop = run_inc(before=shas[2], after=shas[2])
    assert noop.effective_mode == ScanMode.INCREMENTAL  # type: ignore[attr-defined]
    assert noop.scanned_paths == frozenset()  # type: ignore[attr-defined]

    # Fallback 1: no previous scan
    fb1 = run_inc()
    assert fb1.effective_mode == ScanMode.FULL  # type: ignore[attr-defined]
    assert fb1.fallback_reason == FALLBACK_REASONS["no_previous_scan"]  # type: ignore[attr-defined]

    # Fallback 2: unknown before SHA
    fb2 = run_inc(before="deadbeef" * 5)
    assert fb2.effective_mode == ScanMode.FULL  # type: ignore[attr-defined]
    assert fb2.fallback_reason == FALLBACK_REASONS["before_unknown"]  # type: ignore[attr-defined]

    # Fallback 3: divergent history (force push)
    alt_bare, alt_shas = make_repo(tmp_path, [{"div.py": "eval(z)\n"}], name="force_pushed.git")
    alt_outcome = pipeline.execute(
        ScanInputs(
            repo=_repo_ref(last_scanned_sha=shas[2]),
            requested_mode=ScanMode.INCREMENTAL,
            requested_before_sha=shas[2],
            requested_after_sha=None,
            min_severity="low",
            enabled_categories=frozenset({"sast"}),
            excluded_globs=(),
            max_file_size_bytes=4096,
        ),
        CloneSource.local_fixture(alt_bare),
        _deadline(),
    )
    assert alt_outcome.effective_mode == ScanMode.FULL
    assert alt_outcome.commit_sha == alt_shas[0]
    assert alt_outcome.fallback_reason == FALLBACK_REASONS["before_unknown"]

    # Non-ancestor inside same repo (after=shas[0], before=shas[2])
    div_outcome = run_inc(before=shas[2], after=shas[0])
    assert div_outcome.effective_mode == ScanMode.FULL  # type: ignore[attr-defined]
    assert div_outcome.fallback_reason == FALLBACK_REASONS["not_ancestor"]  # type: ignore[attr-defined]


def test_limits_deadlines_shutdown_and_per_file_errors(
    tmp_path: Path,
    valid_env: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workdir_root = tmp_path / "workdir"
    workdir_root.mkdir()
    settings = _settings(valid_env, workdir_root)
    bare, _shas = make_repo(
        tmp_path,
        [{"a.py": "eval(x)\n", "b.py": "eval(y)\n", "c.py": "x = 1\n"}],
    )
    source = CloneSource.local_fixture(bare)

    base_inputs = ScanInputs(
        repo=_repo_ref(),
        requested_mode=ScanMode.FULL,
        requested_before_sha=None,
        requested_after_sha=None,
        min_severity="low",
        enabled_categories=frozenset({"sast"}),
        excluded_globs=(),
        max_file_size_bytes=4096,
    )

    # Unknown after SHA -> commit_not_found
    with pytest.raises(PipelineFailure) as exc_nf:
        ScanPipeline(settings).execute(
            ScanInputs(
                repo=_repo_ref(),
                requested_mode=ScanMode.FULL,
                requested_before_sha=None,
                requested_after_sha="9" * 40,
                min_severity="low",
                enabled_categories=frozenset({"sast"}),
                excluded_globs=(),
                max_file_size_bytes=4096,
            ),
            source,
            _deadline(),
        )
    assert exc_nf.value.code == ScanFailureCode.COMMIT_NOT_FOUND
    assert list(workdir_root.iterdir()) == []

    # Unreachable fixture path -> git_not_found
    missing_source = CloneSource(
        url=(tmp_path / "missing.git").resolve().as_uri(),
        allow_file_protocol=True,
    )
    with pytest.raises(PipelineFailure) as exc_repo:
        ScanPipeline(settings).execute(base_inputs, missing_source, _deadline())
    assert exc_repo.value.code == ScanFailureCode.GIT_NOT_FOUND

    # Too many files
    os.environ["AISCP_SCAN_MAX_FILES"] = "2"
    small_file_settings = load_settings()
    with pytest.raises(PipelineFailure) as exc_files:
        ScanPipeline(small_file_settings).execute(base_inputs, source, _deadline())
    assert exc_files.value.code == ScanFailureCode.TOO_MANY_FILES
    os.environ.pop("AISCP_SCAN_MAX_FILES", None)

    # Repo too large
    monkeypatch.setattr(
        LocalRepository,
        "repository_size_bytes",
        lambda self, *, timeout=10.0: (settings.scan_max_repo_mb + 1) * 1024 * 1024,
    )
    with pytest.raises(PipelineFailure) as exc_size:
        ScanPipeline(settings).execute(base_inputs, source, _deadline())
    assert exc_size.value.code == ScanFailureCode.REPO_TOO_LARGE
    monkeypatch.undo()

    # Deadline expired vs shutdown
    with pytest.raises(PipelineFailure) as exc_timeout:
        ScanPipeline(settings).execute(base_inputs, source, _deadline(expired=True))
    assert exc_timeout.value.code == ScanFailureCode.SCAN_TIMEOUT

    with pytest.raises(ScanAborted) as exc_stop:
        ScanPipeline(settings).execute(base_inputs, source, _deadline(stop=True))
    assert exc_stop.value.reason == "shutdown"

    # Per-file engine error leaves other files intact and keeps errored path out of scanned_paths
    real_scan_text = PatternRuleEngine.scan_text

    def failing_for_b(
        self: PatternRuleEngine,
        path: str,
        text: str,
        *,
        deadline: Deadline,
        **kwargs: object,
    ) -> FileScanResult:
        if path == "b.py":
            return FileScanResult(
                path=path,
                matches=(),
                error=FileError(path=path, code="engine_error", message="boom"),
            )
        return real_scan_text(self, path, text, deadline=deadline)

    monkeypatch.setattr(PatternRuleEngine, "scan_text", failing_for_b)
    err_outcome = ScanPipeline(settings).execute(base_inputs, source, _deadline())
    assert "a.py" in err_outcome.scanned_paths
    assert "b.py" not in err_outcome.scanned_paths
    assert len(err_outcome.file_errors) == 1
    assert err_outcome.file_errors[0].path == "b.py"
    assert list(workdir_root.iterdir()) == []

    # Invalid path entry in tree produces FileError(invalid_path) and stays out of scanned_paths
    monkeypatch.undo()
    real_list_tree = LocalRepository.list_tree

    def list_tree_with_bad_path(
        self: LocalRepository, sha: str, *, timeout: float = 30.0
    ) -> list[TreeEntry]:
        entries = real_list_tree(self, sha, timeout=timeout)
        bad = TreeEntry(
            path="../evil.py",
            mode="100644",
            object_type="blob",
            object_id="0" * 40,
        )
        return [*entries, bad]

    monkeypatch.setattr(LocalRepository, "list_tree", list_tree_with_bad_path)
    bad_path_outcome = ScanPipeline(settings).execute(base_inputs, source, _deadline())
    assert "../evil.py" not in bad_path_outcome.scanned_paths
    assert any(
        err.path == "../evil.py" and err.code == "invalid_path"
        for err in bad_path_outcome.file_errors
    )
    assert list(workdir_root.iterdir()) == []


# --- Hybrid LLM-led scanner (quick task 261209-0o7) -------------------------------------------


class _RecordingLLM:
    provider = "openai"
    model = "fake-model"

    def __init__(self) -> None:
        self.requests: list[str] = []

    def complete_json(self, *, system: str, user: str, budget: CallBudget) -> str:
        self.requests.append(system + "\n" + user)
        verdicts = [{"hint_id": "h1", "verdict": "confirmed"}] if "hint_id=h1" in user else []
        return json.dumps({"findings": [], "hint_verdicts": verdicts})

    def close(self) -> None:
        return None


def _long_deadline() -> Deadline:
    # The AI stage needs request timeout + 30 s of budget before it submits a file.
    return Deadline(monotonic_deadline=time.monotonic() + 3600.0, should_stop=lambda: False)


_AI_RUNTIME = AiProviderRuntime(
    provider="openai", model="fake-model", base_url=None, api_key=SecretStr("sk-not-used-here")
)


def _ai_inputs(**overrides: object) -> ScanInputs:
    base = ScanInputs(
        repo=_repo_ref(),
        requested_mode=ScanMode.FULL,
        requested_before_sha=None,
        requested_after_sha=None,
        min_severity="low",
        enabled_categories=frozenset({"sast", "secrets"}),
        excluded_globs=("vendor/**",),
        max_file_size_bytes=1024,
        ai=_AI_RUNTIME,
    )
    return dataclasses.replace(base, **overrides)  # type: ignore[arg-type]


def test_full_scan_with_ai_confirms_hint_and_keeps_secrets_deterministic(
    tmp_path: Path,
    valid_env: dict[str, str],
) -> None:
    workdir_root = tmp_path / "workdir"
    workdir_root.mkdir()
    settings = _settings(valid_env, workdir_root)
    bare, _ = _make_special_fixture(tmp_path)
    fake = _RecordingLLM()
    pipeline = ScanPipeline(settings, llm_client_factory=lambda _rt, _s: fake)

    outcome = pipeline.execute(_ai_inputs(), CloneSource.local_fixture(bare), _long_deadline())

    by_path = {(f.file_path, f.scanner) for f in outcome.findings}
    assert ("config.py", "aiscp-pattern-rules") in by_path  # secret stays regex
    assert ("app.py", "aiscp-llm") in by_path  # SQL hint confirmed by the LLM
    assert not any(
        f.file_path == "app.py" and f.scanner == "aiscp-pattern-rules" for f in outcome.findings
    )
    assert len(fake.requests) == 2  # app.py and config.py are AI-eligible .py files
    for body in fake.requests:
        assert CANARY_AWS not in body
    assert outcome.ai.status == AiStatus.RAN
    assert outcome.ai.files_analyzed == 2
    assert outcome.ai.hints_confirmed == 1
    assert outcome.scanner_label == "aiscp-llm+aiscp-pattern-rules"
    regex_sql = [
        f
        for f in ScanPipeline(settings)
        .execute(
            _ai_inputs(ai=AiUnavailable(AiStatus.NOT_CONFIGURED)),
            CloneSource.local_fixture(bare),
            _long_deadline(),
        )
        .findings
        if f.file_path == "app.py"
    ]
    assert outcome.hint_fingerprints == frozenset(f.fingerprint for f in regex_sql)
    snapshot_ai = outcome.config_snapshot["ai"]
    assert isinstance(snapshot_ai, dict)
    assert snapshot_ai["status"] == "ran"
    assert snapshot_ai["provider"] == "openai"
    assert "sk-not-used-here" not in repr(outcome)
    assert "sk-not-used-here" not in json.dumps(outcome.config_snapshot)


def test_default_inputs_are_regex_only_and_not_configured(
    tmp_path: Path,
    valid_env: dict[str, str],
) -> None:
    workdir_root = tmp_path / "workdir"
    workdir_root.mkdir()
    settings = _settings(valid_env, workdir_root)
    bare, _ = _make_special_fixture(tmp_path)
    outcome = ScanPipeline(settings).execute(
        _ai_inputs(ai=AiUnavailable(AiStatus.NOT_CONFIGURED)),
        CloneSource.local_fixture(bare),
        _long_deadline(),
    )
    assert outcome.ai.status == AiStatus.NOT_CONFIGURED
    assert all(f.scanner == "aiscp-pattern-rules" for f in outcome.findings)
    assert {f.file_path for f in outcome.findings} == {"app.py", "config.py"}
    assert outcome.scanner_label == "aiscp-pattern-rules"
    assert outcome.hint_fingerprints == frozenset()


def test_sast_disabled_means_ai_not_requested(
    tmp_path: Path,
    valid_env: dict[str, str],
) -> None:
    workdir_root = tmp_path / "workdir"
    workdir_root.mkdir()
    settings = _settings(valid_env, workdir_root)
    bare, _ = _make_special_fixture(tmp_path)
    fake = _RecordingLLM()
    outcome = ScanPipeline(settings, llm_client_factory=lambda _rt, _s: fake).execute(
        _ai_inputs(enabled_categories=frozenset({"secrets"})),
        CloneSource.local_fixture(bare),
        _long_deadline(),
    )
    assert fake.requests == []
    assert outcome.ai.status == AiStatus.NOT_REQUESTED


def test_llm_watch_paths_produce_present_line_keys(
    tmp_path: Path,
    valid_env: dict[str, str],
) -> None:
    workdir_root = tmp_path / "workdir"
    workdir_root.mkdir()
    settings = _settings(valid_env, workdir_root)
    bare, _ = _make_special_fixture(tmp_path)
    outcome = ScanPipeline(settings).execute(
        _ai_inputs(
            ai=AiUnavailable(AiStatus.NOT_CONFIGURED), llm_watch_paths=frozenset({"app.py"})
        ),
        CloneSource.local_fixture(bare),
        _long_deadline(),
    )
    rules = tuple(r for r in default_ruleset() if r.is_secret)
    line = 'cursor.execute(f"SELECT * FROM users WHERE id = {uid}")'
    assert outcome.llm_present_line_keys == {"app.py": frozenset({evidence_line_key(line, rules)})}


def test_only_recognized_source_extensions_are_sent_to_the_llm(
    tmp_path: Path,
    valid_env: dict[str, str],
) -> None:
    """Review CR-01: a regex hit does not make an arbitrary file (.env, .json) an AI candidate."""
    workdir_root = tmp_path / "workdir"
    workdir_root.mkdir()
    settings = _settings(valid_env, workdir_root)
    # INJ-MYSQL-INJ applies to every extension, so each file below has a regex SAST hit.
    vuln = 'mysql_client.execute(f"SELECT * FROM t WHERE x = {user_val}")\n'
    bare, _ = make_repo(
        tmp_path,
        [{"app.py": vuln, "notes.json": vuln, ".env": vuln, "Dockerfile": vuln}],
        name="ext.git",
    )
    fake = _RecordingLLM()
    pipeline = ScanPipeline(settings, llm_client_factory=lambda _rt, _s: fake)
    outcome = pipeline.execute(_ai_inputs(), CloneSource.local_fixture(bare), _long_deadline())
    assert len(fake.requests) == 1
    assert '"app.py"' in fake.requests[0]
    # The non-source files keep their deterministic regex findings.
    regex_paths = {f.file_path for f in outcome.findings if f.scanner == "aiscp-pattern-rules"}
    assert {"notes.json", ".env", "Dockerfile"} <= regex_paths
