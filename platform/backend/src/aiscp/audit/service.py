"""Recording audit events.

``record`` validates the action against ``AuditAction`` and refuses metadata whose keys look like
they could carry a secret, so credentials can never reach the append-only audit log. The row is
added to the caller's session and commits or rolls back with the caller's unit of work.
"""

import re
import uuid
from collections.abc import Mapping
from typing import Any, Final

import structlog
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction, AuditEvent
from aiscp.audit.repository import AuditRepository
from aiscp.core.scope import Scope

# Module-local on purpose (no dependency on aiscp.core.redaction). Substring match, so keys such
# as "github_token" or "client_secret" are rejected too.
_FORBIDDEN_METADATA_KEY_RE: Final = re.compile(
    r"password|passwd|token|secret|api_?key|authorization|cookie|csrf|private_?key",
    re.IGNORECASE,
)


def _find_forbidden_key(value: object, path: str = "") -> str | None:
    """Return the path of the first secret-looking key in nested dicts/lists, else None."""
    if isinstance(value, Mapping):
        for key, child in value.items():
            key_text = str(key)
            child_path = f"{path}.{key_text}" if path else key_text
            if _FORBIDDEN_METADATA_KEY_RE.search(key_text):
                return child_path
            found = _find_forbidden_key(child, child_path)
            if found is not None:
                return found
    elif isinstance(value, list | tuple):
        for index, child in enumerate(value):
            found = _find_forbidden_key(child, f"{path}[{index}]")
            if found is not None:
                return found
    return None


class AuditService:
    def __init__(self, session: Session) -> None:
        self._repository = AuditRepository(session)

    def record(
        self,
        *,
        organization_id: uuid.UUID | Scope,
        action: AuditAction | str,
        actor_user_id: uuid.UUID | None = None,
        target_type: str | None = None,
        target_id: str | None = None,
        metadata: Mapping[str, Any] | None = None,
        request_id: str | None = None,
    ) -> None:
        """Add one audit event to the session.

        ``organization_id`` may be a ``Scope``; its user then becomes the default actor.
        ``request_id`` defaults to the one bound in structlog's context by the request middleware.

        Raises:
            ValueError: unknown action, or a metadata key that looks like a secret. The message
                names the offending key path only, never a value.
        """
        if isinstance(organization_id, Scope):
            if actor_user_id is None:
                actor_user_id = organization_id.user_id
            organization_id = organization_id.organization_id

        try:
            checked_action = AuditAction(action)
        except ValueError:
            raise ValueError(f"unknown audit action {str(action)!r}") from None

        payload = dict(metadata or {})
        forbidden = _find_forbidden_key(payload)
        if forbidden is not None:
            raise ValueError(f"audit metadata key {forbidden!r} looks like a secret; refusing")

        if request_id is None:
            bound = structlog.contextvars.get_contextvars().get("request_id")
            request_id = bound if isinstance(bound, str) else None

        self._repository.add(
            AuditEvent(
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                action=checked_action.value,
                target_type=target_type,
                target_id=target_id,
                metadata_=payload,
                request_id=request_id,
            )
        )
