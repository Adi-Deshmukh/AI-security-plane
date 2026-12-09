"""Disposable workspace directory management outside OneDrive."""

from __future__ import annotations

import os
import shutil
import stat
import tempfile
from collections.abc import Callable
from pathlib import Path
from types import TracebackType


def _validate_no_onedrive(path: Path) -> Path:
    resolved = path.resolve()
    if any(part.lower().startswith("onedrive") for part in resolved.parts):
        raise ValueError("Workspace root must not reside under OneDrive.")
    return resolved


def _handle_readonly(func: Callable[[str], object], path: str, _exc: BaseException) -> None:
    os.chmod(path, stat.S_IWRITE)
    func(path)


class Workspace:
    """Context manager creating isolated repo, hooks, and home directories deleted on exit."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.repo_dir = root / "repo"
        self.hooks_dir = root / "hooks"
        self.home_dir = root / "home"
        self.repo_dir.mkdir(parents=True, exist_ok=True)
        self.hooks_dir.mkdir(parents=True, exist_ok=True)
        self.home_dir.mkdir(parents=True, exist_ok=True)

    @classmethod
    def create(cls, root: Path | None = None) -> Workspace:
        """Create a disposable workspace inside ``root`` (or system temp dir)."""
        if root is not None:
            resolved_parent = _validate_no_onedrive(root)
            resolved_parent.mkdir(parents=True, exist_ok=True)
            work_root = Path(tempfile.mkdtemp(prefix="aiscp-work-", dir=resolved_parent))
        else:
            work_root = Path(tempfile.mkdtemp(prefix="aiscp-work-"))
            _validate_no_onedrive(work_root)
        return cls(work_root)

    def cleanup(self) -> None:
        """Remove the workspace directory tree, handling read-only git pack files."""
        if self.root.exists():
            shutil.rmtree(self.root, onexc=_handle_readonly)

    def __enter__(self) -> Workspace:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.cleanup()
