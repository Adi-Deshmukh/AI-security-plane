"""Unit tests for the ``aiscp worker`` CLI subcommand, signal handling, and import graph."""

from __future__ import annotations

import importlib
import io
import signal
import sys
import threading
from typing import cast

import pytest

from aiscp.cli import EXIT_CONFIG_ERROR, build_parser, main
from aiscp.core.config import load_settings
from aiscp.worker import main as worker_main


def test_cli_worker_help_and_unknown_flag(capsys: pytest.CaptureFixture[str]) -> None:
    parser = build_parser()
    with pytest.raises(SystemExit) as help_exit:
        parser.parse_args(["worker", "--help"])
    assert help_exit.value.code == 0
    captured = capsys.readouterr()
    assert "--once" in captured.out

    with pytest.raises(SystemExit) as bad_flag:
        parser.parse_args(["worker", "--unknown-flag"])
    assert bad_flag.value.code == 2


def test_run_worker_refuses_when_migrations_behind(
    valid_env: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings = load_settings()
    monkeypatch.setattr(worker_main, "check_migrations", lambda _engine: "pending")
    code = worker_main.run_worker(settings, once=True)
    assert code == EXIT_CONFIG_ERROR
    err = capsys.readouterr().err
    assert "Alembic head" in err
    assert settings.database_url.get_secret_value() not in err


def test_signal_handlers_set_stop_event_and_restore() -> None:
    stop_event = threading.Event()
    orig_sigint = signal.getsignal(signal.SIGINT)
    saved = worker_main.install_signal_handlers(stop_event)
    try:
        installed = signal.getsignal(signal.SIGINT)
        assert callable(installed)
        assert stop_event.is_set() is False
        installed(signal.SIGINT, None)
        assert stop_event.is_set() is True
    finally:
        worker_main.restore_signal_handlers(saved)
    assert signal.getsignal(signal.SIGINT) == orig_sigint


def test_cli_worker_once_empty_queue_and_logging(
    valid_env: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    log_buf = io.StringIO()
    monkeypatch.setattr("sys.stderr", log_buf)
    monkeypatch.setattr(worker_main, "check_migrations", lambda _engine: "ok")

    class _EmptyWorker:
        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        def run_once(self) -> bool:
            return False

    monkeypatch.setattr(worker_main, "ScanWorker", _EmptyWorker)
    monkeypatch.setattr(worker_main, "RemediationWorker", _EmptyWorker)
    monkeypatch.setattr(worker_main, "get_engine", lambda _settings: object())

    code = main(["worker", "--once"])
    assert code == 0
    logged = log_buf.getvalue()
    assert "worker.started" in logged
    assert "worker.stopped" in logged
    assert "remediation_lease_seconds" in logged
    assert "remediation_timeout_seconds" in logged
    assert valid_env["AISCP_DATABASE_URL"] not in logged


class _ScriptedWorker:
    """Records every run_once call and can stop the loop after a set number of calls."""

    def __init__(
        self,
        name: str,
        script: list[bool],
        events: list[str],
        *,
        stop_event: threading.Event | None = None,
        stop_after: int | None = None,
    ) -> None:
        self.name = name
        self.script = script
        self.events = events
        self.stop_event = stop_event
        self.stop_after = stop_after
        self.calls = 0

    def run_once(self) -> bool:
        self.events.append(self.name)
        self.calls += 1
        if self.stop_event is not None and self.calls == self.stop_after:
            self.stop_event.set()
        return self.script[(self.calls - 1) % len(self.script)]


class _RecordingEvent:
    """Minimal stop event that records idle waits (typed as threading.Event at the call site)."""

    def __init__(self) -> None:
        self.is_set_result = False
        self.waits: list[float] = []

    def is_set(self) -> bool:
        return self.is_set_result

    def set(self) -> None:
        self.is_set_result = True

    def wait(self, timeout: float | None = None) -> bool:
        if timeout is not None:
            self.waits.append(timeout)
        return self.is_set_result


def test_run_loop_alternates_and_waits_only_when_idle() -> None:
    events: list[str] = []
    fake_event = _RecordingEvent()
    stop_event = cast(threading.Event, fake_event)
    scan = _ScriptedWorker("scan", [False, True, False], events)
    remediation = _ScriptedWorker(
        "remediation",
        [False, False, True],
        events,
        stop_event=stop_event,
        stop_after=3,
    )

    worker_main.run_loop([scan, remediation], stop_event=stop_event, poll_interval=0.25)

    assert events == ["scan", "remediation"] * 3
    assert fake_event.waits == [0.25]


def test_run_loop_does_not_starve_remediation_when_scans_are_busy() -> None:
    events: list[str] = []
    stop_event = threading.Event()
    scan = _ScriptedWorker("scan", [True], events)
    remediation = _ScriptedWorker(
        "remediation", [True], events, stop_event=stop_event, stop_after=4
    )

    worker_main.run_loop([scan, remediation], stop_event=stop_event, poll_interval=0.01)

    assert remediation.calls == 4
    assert scan.calls == 4


def test_run_loop_does_not_starve_scans_when_remediations_are_busy() -> None:
    events: list[str] = []
    stop_event = threading.Event()
    remediation = _ScriptedWorker("remediation", [True], events)
    scan = _ScriptedWorker("scan", [True], events, stop_event=stop_event, stop_after=4)

    worker_main.run_loop([remediation, scan], stop_event=stop_event, poll_interval=0.01)

    assert scan.calls == 4
    assert remediation.calls == 4


def test_cli_worker_once_runs_both_workers_exactly_once(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    class _ScanWorker:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        def run_once(self) -> bool:
            calls.append("scan")
            return False

    class _RemediationWorker:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        def run_once(self) -> bool:
            calls.append("remediation")
            return False

    monkeypatch.setattr(worker_main, "check_migrations", lambda _engine: "ok")
    monkeypatch.setattr(worker_main, "get_engine", lambda _settings: object())
    monkeypatch.setattr(worker_main, "ScanWorker", _ScanWorker)
    monkeypatch.setattr(worker_main, "RemediationWorker", _RemediationWorker)

    assert main(["worker", "--once"]) == 0
    assert calls == ["scan", "remediation"]


def test_web_app_import_graph_does_not_import_worker() -> None:
    for mod in list(sys.modules):
        if mod == "aiscp.worker" or mod.startswith("aiscp.worker."):
            sys.modules.pop(mod, None)
    importlib.import_module("aiscp.main")
    assert "aiscp.worker" not in sys.modules
