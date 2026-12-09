"""Apply a stored, platform-built remediation diff to current file content (quick 261209-u41).

The reviewed artifact is the unified diff in ``remediations.diff`` (built by
:mod:`aiscp.remediation.diff`, with line terminators normalised to ``\\n``). Publishing must put
exactly that change into the repository, so the patched file is re-derived here from the file's
current bytes and then proven against the reviewed diff:

* if the file is byte-identical to the scanned blob, the rebuilt diff must hash to the stored
  ``diff_sha256``;
* if the base moved, every hunk is located by its context (offset search). The rebuilt diff
  must then carry the identical ordered set of removed/added lines, so the platform never
  publishes a change the operator did not review.

Original line endings and a UTF-8 BOM are preserved; added lines take the file's newline style.
Pure functions: no I/O, no network, no code execution.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

from aiscp.remediation.diff import NO_NEWLINE_MARKER, DiffEmpty, build_unified_diff, diff_sha256

_HUNK_RE: Final = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_NEWLINES: Final = ("\r\n", "\n", "\r")
# Generous bound for re-rendering; the stored diff already passed the configured size limit.
_VERIFY_MAX_BYTES: Final = 8 * 1024 * 1024


class PatchConflict(ValueError):
    """The reviewed diff cannot be applied to the current file content."""


class PatchMismatch(ValueError):
    """Applying the diff produced a change that differs from the reviewed diff."""


@dataclass(frozen=True, slots=True)
class _Op:
    kind: str  # " ", "-" or "+"
    body: str
    no_newline: bool


@dataclass(frozen=True, slots=True)
class _Hunk:
    old_start: int
    ops: tuple[_Op, ...]

    @property
    def old_bodies(self) -> list[str]:
        return [op.body for op in self.ops if op.kind in (" ", "-")]


def _parse(diff: str) -> list[_Hunk]:
    hunks: list[_Hunk] = []
    current: list[_Op] | None = None
    old_start = 0
    for raw in diff.split("\n"):
        if raw.startswith(("--- ", "+++ ")) and current is None:
            continue
        match = _HUNK_RE.match(raw)
        if match:
            if current is not None:
                hunks.append(_Hunk(old_start, tuple(current)))
            old_start = int(match.group(1))
            current = []
            continue
        if current is None:
            if raw:
                raise PatchConflict("diff has content outside a hunk")
            continue
        if raw + "\n" == NO_NEWLINE_MARKER:
            if not current:
                raise PatchConflict("no-newline marker without a preceding line")
            last = current[-1]
            current[-1] = _Op(last.kind, last.body, True)
        elif raw[:1] in (" ", "-", "+"):
            current.append(_Op(raw[0], raw[1:], False))
        elif raw == "":
            continue  # trailing split artefact
        else:
            raise PatchConflict("diff has an unrecognised line")
    if current is not None:
        hunks.append(_Hunk(old_start, tuple(current)))
    if not hunks:
        raise PatchConflict("diff has no hunks")
    return hunks


def _split(text: str) -> tuple[list[str], list[str]]:
    """(bodies, endings) per ``str.splitlines`` line; an unterminated last line ends with ""."""
    bodies: list[str] = []
    endings: list[str] = []
    for line in text.splitlines(keepends=True):
        parts = line.splitlines()
        body = parts[0] if parts else ""
        bodies.append(body)
        endings.append(line[len(body) :])
    return bodies, endings


def _file_newline(endings: list[str]) -> str:
    for ending in endings:
        if ending in _NEWLINES:
            return ending
    return "\n"


def _locate(bodies: list[str], old: list[str], expected: int, lower: int) -> int:
    """Index where ``old`` matches ``bodies``, nearest to ``expected`` and not before ``lower``."""
    if not old:
        return max(lower, min(expected, len(bodies)))
    last = len(bodies) - len(old)
    candidates = [pos for pos in range(lower, last + 1) if bodies[pos : pos + len(old)] == old]
    if not candidates:
        raise PatchConflict("hunk context not found in the current file")
    return min(candidates, key=lambda pos: (abs(pos - expected), pos))


def apply_diff(original: str, diff: str) -> str:
    """Apply ``diff`` to ``original`` text, preserving original line endings."""
    bodies, endings = _split(original)
    newline = _file_newline(endings)
    out: list[str] = []
    cursor = 0
    offset = 0
    for hunk in _parse(diff):
        old = hunk.old_bodies
        # "-N,0" means "insert after line N"; otherwise old_start is 1-based.
        expected = (hunk.old_start if not old else hunk.old_start - 1) + offset
        pos = _locate(bodies, old, expected, cursor)
        offset = pos - (hunk.old_start if not old else hunk.old_start - 1)
        out.extend(b + e for b, e in zip(bodies[cursor:pos], endings[cursor:pos], strict=True))
        index = pos
        for op in hunk.ops:
            if op.kind == " ":
                out.append(bodies[index] + endings[index])
                index += 1
            elif op.kind == "-":
                index += 1
            else:
                out.append(op.body + ("" if op.no_newline else newline))
        cursor = index
    out.extend(b + e for b, e in zip(bodies[cursor:], endings[cursor:], strict=True))
    patched = "".join(out)
    # A pure-context last line that gained/lost its terminator is not expressible here; the
    # verification step below rejects any such divergence.
    return patched


def _change_lines(diff: str) -> list[str]:
    return [
        line
        for line in diff.split("\n")
        if line[:1] in ("-", "+") and not line.startswith(("--- ", "+++ "))
    ]


def apply_reviewed_diff(
    *,
    path: str,
    original: str,
    diff: str,
    expected_sha256: str,
    base_unchanged: bool,
) -> str:
    """Patched text for ``original``, proven to carry exactly the reviewed change."""
    patched = apply_diff(original, diff)
    try:
        rebuilt = build_unified_diff(path, original, patched, max_bytes=_VERIFY_MAX_BYTES)
    except DiffEmpty as exc:
        raise PatchMismatch("the diff produced no change") from exc
    if base_unchanged:
        if diff_sha256(rebuilt) != expected_sha256:
            raise PatchMismatch("the rebuilt diff does not match the reviewed diff")
    elif _change_lines(rebuilt) != _change_lines(diff):
        raise PatchMismatch("the change on the moved base differs from the reviewed change")
    return patched
