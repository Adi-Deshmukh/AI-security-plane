"""Audit persistence. Insert-only by design: there are no update or delete methods.

The database enforces the same rule with a trigger (migration 0001).
"""

from sqlalchemy.orm import Session

from aiscp.audit.models import AuditEvent


class AuditRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, event: AuditEvent) -> None:
        self._session.add(event)
