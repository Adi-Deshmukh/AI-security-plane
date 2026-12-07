"""Structured JSON logging pipeline (D-11, T-01-06)."""

import io
import json
import logging
import sys
from typing import Any

import pytest
import structlog

from aiscp.core.config import ConfigError, Settings, load_settings
from aiscp.core.logging import FOREIGN_LOGGERS, configure_logging, get_logger
from aiscp.core.redaction import REDACTED, redact_event

GHP = "ghp_" + "A1b2C3d4E5" * 4
SK_ANT = "sk-ant-" + "api03-" + "Q" * 40


@pytest.fixture
def settings(valid_env: dict[str, str]) -> Settings:
    return load_settings()


def _json_lines(err: str) -> list[dict[str, Any]]:
    lines = [line for line in err.splitlines() if line.strip()]
    return [json.loads(line) for line in lines]


def test_structlog_event_is_one_json_line_with_core_keys(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(settings)
    structlog.contextvars.bind_contextvars(request_id="req-12345678")
    get_logger("aiscp.test").info("thing_happened", answer=42)

    records = _json_lines(capsys.readouterr().err)
    assert len(records) == 1
    record = records[0]
    assert record["event"] == "thing_happened"
    assert record["level"] == "info"
    assert record["logger"] == "aiscp.test"
    assert record["request_id"] == "req-12345678"
    assert record["answer"] == 42
    assert record["timestamp"].endswith("Z")


def test_stdlib_uvicorn_logger_shares_the_pipeline_and_is_redacted(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(settings)
    structlog.contextvars.bind_contextvars(request_id="req-abcdefgh")
    logging.getLogger("uvicorn.error").error("x %s", GHP)

    err = capsys.readouterr().err
    assert GHP not in err
    records = _json_lines(err)
    assert len(records) == 1
    record = records[0]
    assert record["event"] == f"x {REDACTED}"
    assert record["logger"] == "uvicorn.error"
    assert record["level"] == "error"
    assert record["request_id"] == "req-abcdefgh"
    assert "timestamp" in record


def test_sensitive_keys_in_structlog_events_are_masked(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(settings)
    get_logger("aiscp.test").info(
        "login", password="hunter2", headers={"Cookie": "aiscp_session=abc"}, user_id="u1"
    )

    err = capsys.readouterr().err
    assert "hunter2" not in err
    assert "aiscp_session=abc" not in err
    record = _json_lines(err)[0]
    assert record["password"] == REDACTED
    assert record["headers"] == {"Cookie": REDACTED}
    assert record["user_id"] == "u1"


def test_structlog_exception_text_is_redacted_after_formatting(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(settings)
    log = get_logger("aiscp.test")
    try:
        raise RuntimeError(f"upstream rejected {SK_ANT}")
    except RuntimeError:
        log.exception("call_failed")

    err = capsys.readouterr().err
    assert SK_ANT not in err
    record = _json_lines(err)[0]
    assert record["event"] == "call_failed"
    assert "RuntimeError" in record["exception"]
    assert REDACTED in record["exception"]
    assert "Traceback" in record["exception"]


def test_stdlib_exception_text_is_redacted(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(settings)
    try:
        raise ValueError(f"bad token {GHP}")
    except ValueError:
        logging.getLogger("sqlalchemy").exception("db error")

    err = capsys.readouterr().err
    assert GHP not in err
    record = _json_lines(err)[0]
    assert record["logger"] == "sqlalchemy"
    assert "ValueError" in record["exception"]


def test_configure_logging_is_idempotent(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(settings)
    configure_logging(settings)
    get_logger("aiscp.test").info("once")
    logging.getLogger("uvicorn").info("also once")

    records = _json_lines(capsys.readouterr().err)
    assert [r["event"] for r in records] == ["once", "also once"]
    assert len(logging.getLogger().handlers) == 1


def test_foreign_loggers_have_no_own_handlers_and_propagate(settings: Settings) -> None:
    stray = logging.StreamHandler()
    logging.getLogger("uvicorn.access").addHandler(stray)
    logging.getLogger("uvicorn.access").propagate = False

    configure_logging(settings)

    for name in ("uvicorn", "uvicorn.error", "uvicorn.access", "sqlalchemy", "alembic"):
        assert name in FOREIGN_LOGGERS
        logger = logging.getLogger(name)
        assert logger.handlers == []
        assert logger.propagate is True


def test_log_level_is_applied(
    valid_env: dict[str, str], clean_env: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    clean_env.setenv("AISCP_LOG_LEVEL", "WARNING")
    configure_logging(load_settings())
    get_logger("aiscp.test").info("hidden")
    get_logger("aiscp.test").warning("shown")

    records = _json_lines(capsys.readouterr().err)
    assert [r["event"] for r in records] == ["shown"]


def test_invalid_log_level_fails_fast_naming_the_setting(
    valid_env: dict[str, str], clean_env: pytest.MonkeyPatch
) -> None:
    clean_env.setenv("AISCP_LOG_LEVEL", "LOUD")
    with pytest.raises(ConfigError, match="AISCP_LOG_LEVEL") as info:
        configure_logging(load_settings())
    assert "LOUD" not in str(info.value)


def test_console_renderer_is_used_when_json_disabled_and_still_redacts(
    valid_env: dict[str, str], clean_env: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    clean_env.setenv("AISCP_LOG_JSON", "false")
    configure_logging(load_settings())
    get_logger("aiscp.test").info("plain", token="t0ps3cret", note=f"has {GHP}")

    err = capsys.readouterr().err
    assert "plain" in err
    assert "t0ps3cret" not in err
    assert GHP not in err
    with pytest.raises(json.JSONDecodeError):
        json.loads(err.splitlines()[0])


def test_redact_event_runs_immediately_before_the_renderer(settings: Settings) -> None:
    configure_logging(settings)
    formatter = logging.getLogger().handlers[0].formatter
    assert isinstance(formatter, structlog.stdlib.ProcessorFormatter)
    processors = list(formatter.processors)
    assert processors[-2] is redact_event
    assert isinstance(processors[-1], structlog.processors.JSONRenderer)
    assert processors.index(structlog.processors.format_exc_info) < processors.index(redact_event)


def test_write_failure_never_dumps_the_raw_record(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure_logging(settings)
    broken = io.StringIO()
    broken.close()
    fallback = io.StringIO()
    monkeypatch.setattr(sys, "stderr", broken)
    monkeypatch.setattr(sys, "__stderr__", fallback)

    logging.getLogger("uvicorn.error").error("raw %s", GHP)

    notice = fallback.getvalue()
    assert GHP not in notice
    assert "raw" not in notice
    assert "ValueError" in notice
    assert "uvicorn.error" in notice


def test_http_client_loggers_do_not_log_urls_at_info(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(settings)
    logging.getLogger("httpx").info("HTTP Request: GET https://h/x?code=QUERYSECRET")
    logging.getLogger("httpcore").info("connect")
    assert capsys.readouterr().err == ""
