"""Secret redaction for log events (D-11, T-01-06).

Two rules are applied to every log event before it is rendered:

* **Key rule**: the value of any key whose name contains a sensitive word (case-insensitive
  substring match, e.g. ``password``, ``token``, ``authorization``) is replaced wholesale with
  :data:`REDACTED`, whatever its type. This deliberately over-matches (``token_count`` is masked
  too): a false positive costs a log field, a false negative leaks a credential.
* **Value rule**: string values are scanned for well-known credential shapes (GitHub tokens,
  OpenAI/Anthropic/Google API keys, bearer tokens, passwords in URL userinfo) which are masked
  in place, so free text such as exception messages stays readable.

What was redacted is never logged.
"""

import re
from collections.abc import Mapping, MutableMapping
from typing import Any, Final

REDACTED: Final = "[REDACTED]"
MAX_DEPTH: Final = 8

_SENSITIVE_KEY = re.compile(
    r"password|passwd|token|secret|api[_-]?key|authorization|cookie|csrf|private[_-]?key"
    r"|encryption_keys|session_secret|credential",
    re.IGNORECASE,
)

# (pattern, replacement). Order matters: sk-ant- must be tried before the generic sk- form.
_VALUE_PATTERNS: Final[tuple[tuple[re.Pattern[str], str], ...]] = (
    # GitHub classic, OAuth, user-to-server, server-to-server (installation) and refresh tokens.
    (re.compile(r"(?<![A-Za-z0-9_])gh[pousr]_[A-Za-z0-9]{20,}"), REDACTED),
    (re.compile(r"(?<![A-Za-z0-9_])github_pat_[A-Za-z0-9_]{20,}"), REDACTED),
    (re.compile(r"(?<![A-Za-z0-9_-])sk-ant-[A-Za-z0-9_-]{10,}"), REDACTED),
    (re.compile(r"(?<![A-Za-z0-9_-])sk-[A-Za-z0-9_-]{16,}"), REDACTED),
    (re.compile(r"(?<![A-Za-z0-9_-])AIza[0-9A-Za-z_-]{30,}"), REDACTED),
    (re.compile(r"\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE), rf"\1 {REDACTED}"),
    # scheme://user:password@host -> scheme://user:[REDACTED]@host
    (re.compile(r"(?<=://)([^:/?#@\s]+):[^@/?#\s]+@"), rf"\1:{REDACTED}@"),
)

_SCALARS: Final = (int, float, bool, type(None))


def redact_text(text: str) -> str:
    """Mask every known credential shape inside ``text``."""
    for pattern, replacement in _VALUE_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _is_sensitive_key(key: object) -> bool:
    return isinstance(key, str) and _SENSITIVE_KEY.search(key) is not None


def _redact_value(value: Any, depth: int) -> Any:
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, _SCALARS):
        return value
    if depth >= MAX_DEPTH:
        # Too deep (or self-referencing): drop the whole subtree rather than risk a leak.
        return REDACTED
    if isinstance(value, Mapping):
        return {
            key: REDACTED if _is_sensitive_key(key) else _redact_value(item, depth + 1)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_value(item, depth + 1) for item in value]
    if isinstance(value, tuple):
        return tuple(_redact_value(item, depth + 1) for item in value)
    # Anything else would be repr()'d by the renderer; stringify it here so it gets scanned.
    return redact_text(str(value))


def redact_event(
    logger: object, method_name: str, event_dict: MutableMapping[str, Any]
) -> dict[str, Any]:
    """structlog processor: return a redacted copy of ``event_dict``."""
    del logger, method_name
    return {
        key: REDACTED if _is_sensitive_key(key) else _redact_value(value, 1)
        for key, value in event_dict.items()
    }
