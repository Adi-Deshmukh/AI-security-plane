"""Synchronous SQLAlchemy engine and session management (D-07).

The database URL is a secret: it is read from ``Settings.database_url`` only when the engine is
built, never logged, and the engine is created with ``hide_parameters=True`` so bound
parameters never appear in SQLAlchemy error messages or logs.
"""

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from aiscp.core.config import Settings, get_settings

CONNECT_TIMEOUT_SECONDS = 5


def create_db_engine(url: str) -> Engine:
    """Build an engine for ``url`` with the project's safety defaults.

    ``connect_timeout`` bounds how long a request (or the readiness probe) can hang on an
    unreachable database host.
    """
    return create_engine(
        url,
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={"connect_timeout": CONNECT_TIMEOUT_SECONDS},
    )


_engines: dict[str, Engine] = {}
_engines_lock = threading.Lock()


def get_engine(settings: Settings) -> Engine:
    """Return the process-wide engine for the settings' database URL (one pool per URL).

    ``Settings`` is not hashable, so the cache is keyed by the URL. The key stays in process
    memory only, exactly like the engine's own copy of the URL.
    """
    url = settings.database_url.get_secret_value()
    with _engines_lock:
        engine = _engines.get(url)
        if engine is None:
            engine = create_db_engine(url)
            _engines[url] = engine
        return engine


def dispose_engines() -> None:
    """Dispose every cached engine and clear the cache (used on shutdown and in tests)."""
    with _engines_lock:
        for engine in _engines.values():
            engine.dispose()
        _engines.clear()


class SessionFactory:
    """Creates ORM sessions bound to the application engine."""

    def __init__(self, engine: Engine) -> None:
        self._maker = sessionmaker(bind=engine, expire_on_commit=False)

    def __call__(self) -> Session:
        return self._maker()


@contextmanager
def session_scope(settings: Settings | None = None) -> Iterator[Session]:
    """Yield a session that commits on success and rolls back on any exception."""
    factory = SessionFactory(get_engine(settings or get_settings()))
    session = factory()
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()


def get_db(request: Request) -> Iterator[Session]:
    """FastAPI dependency: one session per request, committed on success, rolled back on error.

    Uses the Settings the application was built with (``app.state.settings``), never the
    environment, so the request database is the one ``/health/ready`` probes.

    Always inject it through ``DbSession``: its ``scope="function"`` makes FastAPI exit this
    dependency (and so ``COMMIT``) before the response is sent. With the default
    ``scope="request"`` the commit would run after a 2xx had already gone to the client.
    """
    settings: Settings = request.app.state.settings
    with session_scope(settings) as session:
        yield session


# The one way to get the request session. Every use must share this exact scope so FastAPI's
# per-request dependency cache yields a single session for the dependencies and the handler.
DbSession = Annotated[Session, Depends(get_db, scope="function")]
