"""Hardened git subprocess runner with environment isolation and output redaction."""

from __future__ import annotations

import base64
import binascii
import contextlib
import os
import shutil
import signal
import subprocess
import sys
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from aiscp.core.logging import get_logger
from aiscp.core.redaction import REDACTED, redact_text
from aiscp.gitsource.source import CloneSource

_log = get_logger(__name__)

GitErrorCode = Literal[
    "git_auth",
    "git_not_found",
    "commit_not_found",
    "git_timeout",
    "git_failed",
    "repo_too_large",
]

_SAFE_MESSAGES: dict[GitErrorCode, str] = {
    "git_auth": "Git authentication failed while accessing the repository.",
    "git_not_found": "Repository or requested branch was not found.",
    "commit_not_found": "Requested commit was not found in the repository.",
    "git_timeout": "Git operation timed out before completion.",
    "git_failed": "Git operation failed unexpectedly.",
    "repo_too_large": "Repository exceeds the configured maximum size limit.",
}

_DETAIL_MAX_CHARS = 500
_ALLOWED_ENV_KEYS = frozenset(
    {
        "PATH",
        "SYSTEMROOT",
        "WINDIR",
        "TEMP",
        "TMP",
        "COMSPEC",
    }
)


class GitCommandError(Exception):
    """Typed git failure carrying a fixed API-safe message and bounded redacted detail."""

    def __init__(self, code: GitErrorCode, *, detail: str = "") -> None:
        self.code: GitErrorCode = code
        self.safe_message: str = _SAFE_MESSAGES[code]
        self.detail: str = detail[:_DETAIL_MAX_CHARS]
        super().__init__(self.safe_message)


@dataclass(frozen=True, slots=True)
class GitResult:
    """Output captured from a git command invocation."""

    exit_code: int
    stdout: bytes
    stderr: str


def _secret_candidates(source: CloneSource | None) -> list[str]:
    if source is None:
        return []
    values: list[str] = [v.get_secret_value() for v in source.redact_values if v.get_secret_value()]
    if source.auth_header is not None:
        header = source.auth_header.get_secret_value()
        if header:
            values.append(header)
            prefix = "Authorization: Basic "
            if header.startswith(prefix):
                b64 = header[len(prefix) :].strip()
                if b64:
                    values.append(b64)
                    try:
                        decoded = base64.b64decode(b64).decode("utf-8", errors="replace")
                    except binascii.Error, ValueError:
                        decoded = ""
                    if ":" in decoded:
                        _, token = decoded.split(":", 1)
                        if token:
                            values.append(token)
                    elif decoded:
                        values.append(decoded)
    return sorted(set(values), key=len, reverse=True)


def redact_git_output(text: str, source: CloneSource | None) -> str:
    """Strip any credential material and known secret patterns; cap at 500 chars."""
    cleaned = text
    for secret in _secret_candidates(source):
        cleaned = cleaned.replace(secret, REDACTED)
    cleaned = redact_text(cleaned).strip()
    return cleaned[:_DETAIL_MAX_CHARS]


def _is_allowed_parent_env_key(key: str) -> bool:
    upper = key.upper()
    return upper in _ALLOWED_ENV_KEYS or upper == "LANG" or upper.startswith("LC_")


def build_git_env(
    source: CloneSource | None,
    *,
    hooks_dir: Path,
    home_dir: Path,
    base_env: Mapping[str, str] = os.environ,
) -> dict[str, str]:
    """Construct an isolated child environment with GIT_CONFIG_* auth/protocol settings."""
    env: dict[str, str] = {
        key: value for key, value in base_env.items() if _is_allowed_parent_env_key(key)
    }
    home_str = str(home_dir)
    env.update(
        {
            "GIT_TERMINAL_PROMPT": "0",
            "GCM_INTERACTIVE": "never",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_LFS_SKIP_SMUDGE": "1",
            "HOME": home_str,
            "USERPROFILE": home_str,
            "XDG_CONFIG_HOME": home_str,
        }
    )

    config_pairs: list[tuple[str, str]] = [
        ("core.hooksPath", str(hooks_dir)),
        ("protocol.allow", "never"),
        ("protocol.https.allow", "always"),
        ("credential.helper", ""),
        ("core.fsmonitor", "false"),
        ("submodule.recurse", "false"),
        ("fetch.recurseSubmodules", "false"),
        ("core.longpaths", "true"),
    ]
    if source is not None and source.allow_file_protocol:
        config_pairs.append(("protocol.file.allow", "always"))
    if source is not None and source.auth_header is not None:
        config_pairs.append(("http.extraHeader", source.auth_header.get_secret_value()))

    env["GIT_CONFIG_COUNT"] = str(len(config_pairs))
    for idx, (cfg_key, cfg_val) in enumerate(config_pairs):
        env[f"GIT_CONFIG_KEY_{idx}"] = cfg_key
        env[f"GIT_CONFIG_VALUE_{idx}"] = cfg_val
    return env


def _classify_git_failure(stderr_text: str) -> GitErrorCode:
    lowered = stderr_text.lower()
    if any(
        marker in lowered
        for marker in (
            "authentication failed",
            "could not read username",
            "403",
            "invalid username or token",
            "bad credentials",
        )
    ):
        return "git_auth"
    if any(
        marker in lowered
        for marker in (
            "repository not found",
            "does not appear to be a git repository",
            "couldn't find remote ref",
            "could not read from remote repository",
        )
    ):
        return "git_not_found"
    return "git_failed"


def _kill_process_tree(proc: subprocess.Popen[bytes]) -> None:
    if sys.platform == "win32":
        taskkill = shutil.which("taskkill")
        if taskkill is not None:
            # Resolved Windows system binary killing only the spawned process tree.
            subprocess.run(  # noqa: S603
                [taskkill, "/T", "/F", "/PID", str(proc.pid)],
                check=False,
                capture_output=True,
                timeout=5,
            )
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    with contextlib.suppress(OSError):
        proc.kill()


def _extract_subcommand(args: Sequence[str]) -> str:
    skip_next = False
    for arg in args:
        if skip_next:
            skip_next = False
            continue
        if arg in ("-c", "-C", "--git-dir", "--work-tree"):
            skip_next = True
            continue
        if arg.startswith("-"):
            continue
        return arg
    return ""


class GitRunner:
    """Executes git commands without a shell inside a locked-down environment."""

    def __init__(self, executable: str = "git", *, hooks_dir: Path, home_dir: Path) -> None:
        resolved = shutil.which(executable)
        if resolved is None:
            candidate = Path(executable)
            if candidate.is_file():
                resolved = str(candidate)
        if resolved is None:
            raise RuntimeError("git executable could not be resolved on PATH.")
        self._executable = resolved
        self._hooks_dir = hooks_dir
        self._home_dir = home_dir

    def run(
        self,
        args: Sequence[str],
        *,
        cwd: Path,
        source: CloneSource | None,
        timeout: float,
        stdin: bytes | None = None,
        ok_exit_codes: Collection[int] = (0,),
    ) -> GitResult:
        """Run a git argv list and return captured output or raise GitCommandError."""
        _log.debug("git.run", subcommand=_extract_subcommand(args))

        env = build_git_env(source, hooks_dir=self._hooks_dir, home_dir=self._home_dir)
        argv = [self._executable, *args]
        # Executable resolved once via shutil.which; shell=False; argv list and scrubbed env.
        proc = subprocess.Popen(  # noqa: S603
            argv,
            cwd=cwd,
            env=env,
            stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0,
            start_new_session=sys.platform != "win32",
        )
        try:
            stdout_bytes, stderr_bytes = proc.communicate(input=stdin, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            _kill_process_tree(proc)
            try:
                _, tail_err = proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                tail_err = b""
            raw_err = tail_err or (exc.stderr if isinstance(exc.stderr, bytes) else b"")
            detail = redact_git_output(raw_err.decode("utf-8", errors="replace"), source)
            raise GitCommandError("git_timeout", detail=detail) from exc

        stderr_text = redact_git_output(stderr_bytes.decode("utf-8", errors="replace"), source)
        if proc.returncode not in ok_exit_codes:
            code = _classify_git_failure(stderr_text)
            raise GitCommandError(code, detail=stderr_text)
        return GitResult(exit_code=proc.returncode, stdout=stdout_bytes, stderr=stderr_text)
