"""Standalone worker process entrypoint with migration verification and signal handling."""

from __future__ import annotations

import os
import signal
import socket
import sys
import threading
import uuid
from types import FrameType
from typing import Any

from aiscp.core.config import Settings
from aiscp.core.db import SessionFactory, get_engine
from aiscp.core.logging import configure_logging, get_logger
from aiscp.health.service import check_migrations
from aiscp.worker.pipeline import ScanPipeline
from aiscp.worker.runner import ScanWorker

_log = get_logger(__name__)


def make_worker_id() -> str:
    """Build a unique per-process worker identifier for lease fencing."""
    return f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"


def install_signal_handlers(stop_event: threading.Event) -> list[tuple[int, Any]]:
    """Install SIGINT/SIGTERM (plus SIGBREAK on Windows) handlers returning originals."""
    installed: list[tuple[int, Any]] = []

    def _handle_stop(_signum: int, _frame: FrameType | None) -> None:
        stop_event.set()

    signals: list[int] = [signal.SIGINT, signal.SIGTERM]
    sigbreak = getattr(signal, "SIGBREAK", None)
    if isinstance(sigbreak, int):
        signals.append(sigbreak)

    for sig in signals:
        previous = signal.getsignal(sig)
        signal.signal(sig, _handle_stop)
        installed.append((sig, previous))
    return installed


def restore_signal_handlers(previous: list[tuple[int, Any]]) -> None:
    """Restore signal handlers saved by ``install_signal_handlers``."""
    for sig, handler in previous:
        signal.signal(sig, handler)


def run_worker(settings: Settings, *, once: bool = False) -> int:
    """Validate migrations, run the scan worker loop (or single cycle), and exit cleanly."""
    configure_logging(settings)
    engine = get_engine(settings)
    if check_migrations(engine) != "ok":
        print(
            "Database schema is missing or not at Alembic head. "
            "Run migrations (or start the API launcher) before starting the worker.",
            file=sys.stderr,
        )
        return 2

    worker_id = make_worker_id()
    stop_event = threading.Event()
    saved_signals = install_signal_handlers(stop_event)

    _log.info(
        "worker.started",
        worker_id=worker_id,
        once=once,
        poll_interval_seconds=settings.worker_poll_interval_seconds,
        scan_lease_seconds=settings.scan_lease_seconds,
        scan_timeout_seconds=settings.scan_timeout_seconds,
    )
    if settings.scan_clone_source_override_dir is not None:
        _log.warning("scan.clone_source.override_active")

    try:
        worker = ScanWorker(
            settings,
            SessionFactory(engine),
            pipeline=ScanPipeline(settings),
            worker_id=worker_id,
            stop_event=stop_event,
        )
        if once:
            worker.run_once()
        else:
            worker.run_forever()
    finally:
        restore_signal_handlers(saved_signals)
        _log.info("worker.stopped", worker_id=worker_id)
    return 0
