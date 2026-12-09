"""Standalone worker process entrypoint with migration verification and signal handling."""

from __future__ import annotations

import os
import signal
import socket
import sys
import threading
import uuid
from collections.abc import Sequence
from types import FrameType
from typing import Any, Protocol

from aiscp.core.config import Settings
from aiscp.core.db import SessionFactory, get_engine
from aiscp.core.logging import configure_logging, get_logger
from aiscp.devtools.fake_remediation_llm import (
    FAKE_PROVENANCE,
    fake_remediation_client_factory,
)
from aiscp.health.service import check_migrations
from aiscp.worker.pipeline import ScanPipeline
from aiscp.worker.remediation_runner import RemediationWorker
from aiscp.worker.runner import ScanWorker

_log = get_logger(__name__)


class _RunsOnce(Protocol):
    """A worker that processes at most one job per call."""

    def run_once(self) -> bool: ...


def run_loop(
    workers: Sequence[_RunsOnce], *, stop_event: threading.Event, poll_interval: float
) -> None:
    """Run every worker each iteration; wait only when none of them found work.

    Each ``run_once()`` is evaluated unconditionally so a busy worker cannot starve the others.
    """
    while not stop_event.is_set():
        did_work = False
        for worker in workers:
            if stop_event.is_set():
                break
            did_work = worker.run_once() or did_work
        if not did_work:
            stop_event.wait(poll_interval)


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

    fake_remediation_llm = settings.remediation_test_fake_llm
    if fake_remediation_llm:
        _log.warning("remediation.fake_llm.active")
    _log.info(
        "worker.started",
        worker_id=worker_id,
        once=once,
        poll_interval_seconds=settings.worker_poll_interval_seconds,
        scan_lease_seconds=settings.scan_lease_seconds,
        scan_timeout_seconds=settings.scan_timeout_seconds,
        remediation_lease_seconds=settings.remediation_lease_seconds,
        remediation_timeout_seconds=settings.remediation_timeout_seconds,
    )
    if settings.scan_clone_source_override_dir is not None:
        _log.warning("scan.clone_source.override_active")

    try:
        session_factory = SessionFactory(engine)
        if fake_remediation_llm:
            remediation_worker = RemediationWorker(
                settings,
                session_factory,
                worker_id=worker_id,
                stop_event=stop_event,
                llm_client_factory=fake_remediation_client_factory,
                provenance_label=lambda _runtime: FAKE_PROVENANCE,
            )
        else:
            remediation_worker = RemediationWorker(
                settings, session_factory, worker_id=worker_id, stop_event=stop_event
            )
        workers: Sequence[_RunsOnce] = [
            ScanWorker(
                settings,
                session_factory,
                pipeline=ScanPipeline(settings),
                worker_id=worker_id,
                stop_event=stop_event,
            ),
            remediation_worker,
        ]
        if once:
            for worker in workers:
                if stop_event.is_set():
                    break
                worker.run_once()
        else:
            run_loop(
                workers,
                stop_event=stop_event,
                poll_interval=settings.worker_poll_interval_seconds,
            )
    finally:
        restore_signal_handlers(saved_signals)
        _log.info("worker.stopped", worker_id=worker_id)
    return 0
