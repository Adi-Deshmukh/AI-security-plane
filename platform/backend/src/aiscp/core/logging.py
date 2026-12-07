"""Structured logging (D-11).

structlog and the standard library share one processor chain, rendered by a single root
``StreamHandler`` (stderr) through :class:`structlog.stdlib.ProcessorFormatter`:

    merge_contextvars -> add_log_level -> add_logger_name -> TimeStamper(iso, utc)
    -> format_exc_info -> redact_event -> JSONRenderer | ConsoleRenderer

Exception text is formatted *before* redaction so tracebacks are scanned too. Third-party
loggers (uvicorn, SQLAlchemy, Alembic) lose their own handlers and propagate to the root.

Run the API with ``uvicorn aiscp.main:create_app --factory --no-access-log``: request logging is
done by ``RequestContextMiddleware`` and uvicorn's access log would duplicate it (and include
query strings).
"""

import logging
import sys
from typing import Final, TextIO

import structlog
from structlog.typing import Processor

from aiscp.core.config import ConfigError, Settings
from aiscp.core.redaction import redact_event

FOREIGN_LOGGERS: Final = (
    "uvicorn",
    "uvicorn.error",
    "uvicorn.access",
    "sqlalchemy",
    "sqlalchemy.engine",
    "alembic",
)


_LEVELS: Final = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


class _AiscpHandler(logging.StreamHandler[TextIO]):
    """Marker subclass so the handler installed here can be found and replaced."""


def _pre_chain() -> list[Processor]:
    return [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
    ]


def _remove_root_handlers(root: logging.Logger) -> None:
    for handler in list(root.handlers):
        root.removeHandler(handler)
        if isinstance(handler, _AiscpHandler):
            handler.close()


def configure_logging(settings: Settings) -> None:
    """Install the shared pipeline. Safe to call repeatedly (each call replaces the last).

    Any handler already on the root logger is removed so exactly one handler renders output.
    """
    level = settings.log_level.upper()
    if level not in _LEVELS:
        raise ConfigError(
            "invalid configuration:\n  AISCP_LOG_LEVEL: must be one of " + ", ".join(_LEVELS)
        )
    renderer: Processor = (
        structlog.processors.JSONRenderer()
        if settings.log_json
        else structlog.dev.ConsoleRenderer(colors=False)
    )
    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=_pre_chain(),
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.format_exc_info,
            redact_event,
            renderer,
        ],
    )
    handler = _AiscpHandler(sys.stderr)
    handler.setFormatter(formatter)

    root = logging.getLogger()
    _remove_root_handlers(root)
    root.addHandler(handler)
    root.setLevel(level)

    for name in FOREIGN_LOGGERS:
        foreign = logging.getLogger(name)
        foreign.handlers.clear()
        foreign.propagate = True
        foreign.setLevel(logging.NOTSET)

    structlog.configure(
        processors=[
            *_pre_chain(),
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )


def reset_logging() -> None:
    """Remove the installed handler and restore structlog defaults (used by tests)."""
    _remove_root_handlers(logging.getLogger())
    structlog.reset_defaults()
    structlog.contextvars.clear_contextvars()


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """Return a structlog logger bound to the stdlib logger ``name``."""
    return structlog.stdlib.get_logger(name)
