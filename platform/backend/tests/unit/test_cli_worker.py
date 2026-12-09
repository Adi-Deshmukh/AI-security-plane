"""Unit tests for the ``aiscp worker`` CLI subcommand, signal handling, and import graph."""

from __future__ import annotations

import importlib
import io
import signal
import sys
import threading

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
    monkeypatch.setattr(worker_main, "get_engine", lambda _settings: object())

    code = main(["worker", "--once"])
    assert code == 0
    logged = log_buf.getvalue()
    assert "worker.started" in logged
    assert "worker.stopped" in logged
    assert valid_env["AISCP_DATABASE_URL"] not in logged


def test_web_app_import_graph_does_not_import_worker() -> None:
    for mod in list(sys.modules):
        if mod == "aiscp.worker" or mod.startswith("aiscp.worker."):
            sys.modules.pop(mod, None)
    importlib.import_module("aiscp.main")
    assert "aiscp.worker" not in sys.modules
