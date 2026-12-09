"""Wire-format and failure-handling tests for the httpx LLM clients (quick task 261209-0o7).

No real network: every request goes to an ``httpx.MockTransport``.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterator

import httpx
import pytest
from pydantic import SecretStr

from aiscp.ai.client import (
    MAX_RESPONSE_BYTES,
    CallBudget,
    LLMAuthError,
    LLMBudgetExhaustedError,
    LLMCancelledError,
    LLMClient,
    LLMError,
    LLMMalformedResponseError,
    LLMRequestError,
    LLMTransientError,
    build_llm_client,
)
from aiscp.ai.types import AiProviderRuntime
from aiscp.core.config import Settings, load_settings

CANARY_KEY = "sk-canary-ai-key-0123456789abcdefXYZ"

Handler = Callable[[httpx.Request], httpx.Response]


class Recorder:
    def __init__(self, handler: Handler) -> None:
        self.handler = handler
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.handler(request)

    def bodies(self) -> list[dict[str, object]]:
        return [json.loads(r.content) for r in self.requests]


class Sleeps:
    def __init__(self) -> None:
        self.calls: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


@pytest.fixture
def settings(valid_env: dict[str, str]) -> Settings:
    return load_settings()


def _runtime(provider: str, base_url: str | None = None) -> AiProviderRuntime:
    return AiProviderRuntime(
        provider=provider, model="model-x", base_url=base_url, api_key=SecretStr(CANARY_KEY)
    )


def _openai_ok(content: str = '{"findings": []}') -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def _anthropic_ok(text: str = '{"findings": []}') -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "content": [
                {"type": "text", "text": text[:5]},
                {"type": "tool_use", "id": "x"},
                {"type": "text", "text": text[5:]},
            ]
        },
    )


def _public_resolver(host: str, port: int) -> list[str]:
    return ["93.184.216.34"]


def _budget(timeout: float = 5.0, total: float = 600.0) -> CallBudget:
    return CallBudget.starting_now(timeout, total)


def _client(
    settings: Settings,
    provider: str,
    rec: Recorder,
    sleeps: Sleeps | None = None,
    base_url: str | None = None,
    resolver: Callable[[str, int], list[str]] = _public_resolver,
) -> LLMClient:
    # No jitter in tests, so the recorded backoff is the exponential cap itself.
    return build_llm_client(
        _runtime(provider, base_url),
        settings,
        transport=httpx.MockTransport(rec),
        sleep=sleeps if sleeps is not None else Sleeps(),
        jitter=lambda cap: cap,
        resolver=resolver,
    )


@pytest.mark.parametrize(
    ("provider", "base_url", "expected_url"),
    [
        ("openai", None, "https://api.openai.com/v1/chat/completions"),
        ("grok", None, "https://api.x.ai/v1/chat/completions"),
        (
            "gemini",
            None,
            "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        ),
        (
            "openai_compatible",
            "https://llm.example.com/v1/",
            "https://llm.example.com/v1/chat/completions",
        ),
        (
            "openai_compatible",
            "https://llm.example.com/v1/chat/completions",
            "https://llm.example.com/v1/chat/completions",
        ),
    ],
)
def test_openai_style_wire_format(
    settings: Settings, provider: str, base_url: str | None, expected_url: str
) -> None:
    rec = Recorder(lambda _r: _openai_ok('{"findings": [1]}'))
    client = _client(settings, provider, rec, base_url=base_url)
    out = client.complete_json(system="SYS", user="USER", budget=_budget())
    client.close()

    assert out == '{"findings": [1]}'
    assert len(rec.requests) == 1
    req = rec.requests[0]
    assert req.method == "POST"
    assert str(req.url) == expected_url
    assert req.headers["authorization"] == f"Bearer {CANARY_KEY}"
    body = rec.bodies()[0]
    assert body["model"] == "model-x"
    assert body["temperature"] == 0
    assert body["response_format"] == {"type": "json_object"}
    assert body["messages"] == [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "USER"},
    ]


def test_openai_compatible_rejects_unsafe_base_url(settings: Settings) -> None:
    rec = Recorder(lambda _r: _openai_ok())
    with pytest.raises(LLMRequestError):
        _client(settings, "openai_compatible", rec, base_url="http://10.0.0.5/v1")
    with pytest.raises(LLMRequestError):
        _client(settings, "openai_compatible", rec, base_url=None)
    assert rec.requests == []


@pytest.mark.parametrize("status", [400, 422])
def test_openai_400_or_422_retries_once_in_compat_mode(settings: Settings, status: int) -> None:
    responses = iter([httpx.Response(status, json={"error": "bad"}), _openai_ok()])
    rec = Recorder(lambda _r: next(responses))
    client = _client(settings, "openai", rec)
    assert client.complete_json(system="S", user="U", budget=_budget()) == '{"findings": []}'
    bodies = rec.bodies()
    assert len(bodies) == 2
    assert "response_format" in bodies[0]
    assert "response_format" not in bodies[1]
    assert "temperature" not in bodies[1]


def test_openai_second_400_raises_request_error(settings: Settings) -> None:
    rec = Recorder(lambda _r: httpx.Response(400, json={"error": "bad"}))
    client = _client(settings, "openai", rec)
    with pytest.raises(LLMRequestError) as info:
        client.complete_json(system="S", user="U", budget=_budget())
    assert info.value.status_code == 400
    assert len(rec.requests) == 2


def test_anthropic_wire_format_and_text_concatenation(settings: Settings) -> None:
    rec = Recorder(lambda _r: _anthropic_ok('{"findings": []}'))
    client = _client(settings, "anthropic", rec)
    out = client.complete_json(system="SYS", user="USER", budget=_budget())
    assert out == '{"findings": []}'
    req = rec.requests[0]
    assert str(req.url) == "https://api.anthropic.com/v1/messages"
    assert req.headers["x-api-key"] == CANARY_KEY
    assert req.headers["anthropic-version"] == "2023-06-01"
    assert "authorization" not in req.headers
    body = rec.bodies()[0]
    assert body["model"] == "model-x"
    assert body["system"] == "SYS"
    assert body["temperature"] == 0
    assert body["max_tokens"] == 8192
    assert body["messages"] == [{"role": "user", "content": "USER"}]


def test_anthropic_without_text_blocks_is_malformed(settings: Settings) -> None:
    rec = Recorder(lambda _r: httpx.Response(200, json={"content": [{"type": "tool_use"}]}))
    client = _client(settings, "anthropic", rec)
    with pytest.raises(LLMMalformedResponseError):
        client.complete_json(system="S", user="U", budget=_budget())


def test_bad_envelope_is_malformed(settings: Settings) -> None:
    rec = Recorder(lambda _r: httpx.Response(200, json={"choices": []}))
    client = _client(settings, "openai", rec)
    with pytest.raises(LLMMalformedResponseError):
        client.complete_json(system="S", user="U", budget=_budget())
    rec2 = Recorder(lambda _r: httpx.Response(200, content=b"not json"))
    client2 = _client(settings, "openai", rec2)
    with pytest.raises(LLMMalformedResponseError):
        client2.complete_json(system="S", user="U", budget=_budget())


def test_429_honors_retry_after(settings: Settings) -> None:
    responses = iter([httpx.Response(429, headers={"Retry-After": "3"}), _openai_ok()])
    rec = Recorder(lambda _r: next(responses))
    sleeps = Sleeps()
    client = _client(settings, "openai", rec, sleeps)
    assert client.complete_json(system="S", user="U", budget=_budget()) == '{"findings": []}'
    assert sleeps.calls == [3.0]
    assert len(rec.requests) == 2


def test_retry_after_is_clamped(settings: Settings) -> None:
    responses = iter([httpx.Response(429, headers={"Retry-After": "999"}), _openai_ok()])
    rec = Recorder(lambda _r: next(responses))
    sleeps = Sleeps()
    client = _client(settings, "openai", rec, sleeps)
    client.complete_json(system="S", user="U", budget=_budget())
    assert sleeps.calls == [30.0]


def test_5xx_exponential_backoff_then_transient_error(settings: Settings) -> None:
    rec = Recorder(lambda _r: httpx.Response(503))
    sleeps = Sleeps()
    client = _client(settings, "anthropic", rec, sleeps)
    with pytest.raises(LLMTransientError) as info:
        client.complete_json(system="S", user="U", budget=_budget())
    assert info.value.status_code == 503
    # scan_ai_max_retries defaults to 2: 3 attempts, backoff 1 then 2 seconds.
    assert len(rec.requests) == 3
    assert sleeps.calls == [1.0, 2.0]


def test_timeouts_are_retried(settings: Settings) -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ReadTimeout("slow", request=request)
        return _openai_ok()

    rec = Recorder(handler)
    sleeps = Sleeps()
    client = _client(settings, "openai", rec, sleeps)
    assert client.complete_json(system="S", user="U", budget=_budget()) == '{"findings": []}'
    assert sleeps.calls == [1.0]

    always = Recorder(lambda r: (_ for _ in ()).throw(httpx.ConnectTimeout("x", request=r)))
    client2 = _client(settings, "openai", always, Sleeps())
    with pytest.raises(LLMTransientError):
        client2.complete_json(system="S", user="U", budget=_budget())
    assert len(always.requests) == 3


@pytest.mark.parametrize("status", [401, 403])
@pytest.mark.parametrize("provider", ["openai", "anthropic"])
def test_auth_errors_are_not_retried(settings: Settings, status: int, provider: str) -> None:
    rec = Recorder(lambda _r: httpx.Response(status, json={"error": CANARY_KEY}))
    sleeps = Sleeps()
    client = _client(settings, provider, rec, sleeps)
    with pytest.raises(LLMAuthError) as info:
        client.complete_json(system="S", user="U", budget=_budget())
    assert info.value.status_code == status
    assert len(rec.requests) == 1
    assert sleeps.calls == []


def test_redirect_is_not_followed(settings: Settings) -> None:
    rec = Recorder(
        lambda _r: httpx.Response(307, headers={"Location": "https://evil.example.net/steal"})
    )
    client = _client(settings, "openai", rec)
    with pytest.raises(LLMRequestError):
        client.complete_json(system="S", user="U", budget=_budget())
    assert len(rec.requests) == 1
    assert rec.requests[0].url.host == "api.openai.com"


def test_oversized_response_is_refused(settings: Settings) -> None:
    big = b"x" * (MAX_RESPONSE_BYTES + 10)
    rec = Recorder(lambda _r: httpx.Response(200, content=big))
    client = _client(settings, "openai", rec)
    with pytest.raises(LLMRequestError):
        client.complete_json(system="S", user="U", budget=_budget())


def test_other_4xx_raise_request_error_without_retry(settings: Settings) -> None:
    rec = Recorder(lambda _r: httpx.Response(404))
    client = _client(settings, "anthropic", rec)
    with pytest.raises(LLMRequestError) as info:
        client.complete_json(system="S", user="U", budget=_budget())
    assert info.value.status_code == 404
    assert len(rec.requests) == 1


def test_key_never_in_exception_text_or_client_repr(settings: Settings) -> None:
    cases: list[Handler] = [
        lambda _r: httpx.Response(401, json={"error": CANARY_KEY}),
        lambda _r: httpx.Response(500, json={"error": CANARY_KEY}),
        lambda _r: httpx.Response(404, json={"error": CANARY_KEY}),
        lambda _r: httpx.Response(200, json={"choices": CANARY_KEY}),
        lambda _r: httpx.Response(302, headers={"Location": f"https://x.example/{CANARY_KEY}"}),
    ]
    for handler in cases:
        for provider in ("openai", "anthropic"):
            client = _client(settings, provider, Recorder(handler))
            assert CANARY_KEY not in repr(client)
            assert CANARY_KEY not in str(client)
            with pytest.raises(LLMError) as info:
                client.complete_json(system="S", user="U", budget=_budget())
            assert CANARY_KEY not in str(info.value)
            assert CANARY_KEY not in repr(info.value)
            assert info.value.__cause__ is None
    assert CANARY_KEY not in repr(_runtime("openai"))


# --- Review fixes: budget (CR-02), stop (WR-02), errors (WR-01), host checks (WR-04), IN-03 ---


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_budget_stops_retries_and_never_sleeps_past_it(settings: Settings) -> None:
    clock = FakeClock()

    def handler(_r: httpx.Request) -> httpx.Response:
        clock.now += 40.0  # each attempt takes 40 s of (fake) wall-clock time
        return httpx.Response(503)

    rec = Recorder(handler)
    sleeps = Sleeps()
    client = _client(settings, "openai", rec, sleeps)
    budget = CallBudget(request_timeout=120.0, deadline=clock.now + 41.5, clock=clock)
    with pytest.raises(LLMBudgetExhaustedError):
        client.complete_json(system="S", user="U", budget=budget)
    # One attempt fits; the 1 s backoff plus the next attempt would not.
    assert len(rec.requests) == 1
    assert sleeps.calls == []


def test_attempt_timeout_is_bounded_by_remaining_budget(settings: Settings) -> None:
    clock = FakeClock()
    seen: list[dict[str, float | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.extensions["timeout"])
        return _openai_ok()

    client = _client(settings, "openai", Recorder(handler))
    budget = CallBudget(request_timeout=120.0, deadline=clock.now + 20.0, clock=clock)
    client.complete_json(system="S", user="U", budget=budget)
    assert seen[0]["read"] == pytest.approx(20.0)
    assert seen[0]["connect"] == pytest.approx(20.0)


def test_exhausted_budget_sends_nothing(settings: Settings) -> None:
    clock = FakeClock()
    rec = Recorder(lambda _r: _openai_ok())
    client = _client(settings, "anthropic", rec)
    with pytest.raises(LLMBudgetExhaustedError):
        client.complete_json(
            system="S", user="U", budget=CallBudget(120.0, deadline=clock.now + 0.5, clock=clock)
        )
    assert rec.requests == []


def test_trickling_response_is_cut_at_the_attempt_wall_clock(settings: Settings) -> None:
    clock = FakeClock()

    class Trickle(httpx.SyncByteStream):
        def __iter__(self) -> Iterator[bytes]:
            for _ in range(10):
                clock.now += 3.0  # one byte every 3 s never trips httpx's per-read timeout
                yield b"x"

    rec = Recorder(lambda _r: httpx.Response(200, stream=Trickle()))
    sleeps = Sleeps()
    client = _client(settings, "openai", rec, sleeps)
    budget = CallBudget(request_timeout=10.0, deadline=clock.now + 1000.0, clock=clock)
    with pytest.raises(LLMTransientError):
        client.complete_json(system="S", user="U", budget=budget)
    assert len(rec.requests) == 3  # each attempt cut at 10 s, then retried


def test_stop_event_short_circuits_before_request_and_backoff(settings: Settings) -> None:
    stop = threading.Event()
    stop.set()
    rec = Recorder(lambda _r: _openai_ok())
    client = _client(settings, "openai", rec)
    with pytest.raises(LLMCancelledError):
        client.complete_json(
            system="S", user="U", budget=CallBudget.starting_now(5.0, 600.0, stop=stop)
        )
    assert rec.requests == []

    # Without an injected sleep, backoff waits on the stop event and is interrupted by it.
    stop2 = threading.Event()

    def handler(_r: httpx.Request) -> httpx.Response:
        stop2.set()
        return httpx.Response(503, headers={"Retry-After": "30"})

    rec2 = Recorder(handler)
    real = build_llm_client(
        _runtime("openai"), settings, transport=httpx.MockTransport(rec2), jitter=lambda c: c
    )
    started = time.monotonic()
    with pytest.raises(LLMCancelledError):
        real.complete_json(
            system="S", user="U", budget=CallBudget.starting_now(5.0, 600.0, stop=stop2)
        )
    assert time.monotonic() - started < 5.0
    assert len(rec2.requests) == 1


def test_non_transport_httpx_errors_become_request_errors(settings: Settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.DecodingError("bad content-encoding", request=request)

    rec = Recorder(handler)
    client = _client(settings, "openai", rec)
    with pytest.raises(LLMRequestError) as info:
        client.complete_json(system="S", user="U", budget=_budget())
    assert info.value.__cause__ is None
    assert len(rec.requests) == 1


def test_default_backoff_has_jitter(settings: Settings) -> None:
    rec = Recorder(lambda _r: httpx.Response(503))
    sleeps = Sleeps()
    client = build_llm_client(
        _runtime("openai"), settings, transport=httpx.MockTransport(rec), sleep=sleeps
    )
    with pytest.raises(LLMTransientError):
        client.complete_json(system="S", user="U", budget=_budget())
    assert len(sleeps.calls) == 2
    assert 0.5 <= sleeps.calls[0] <= 1.0
    assert 1.0 <= sleeps.calls[1] <= 2.0


def test_environment_proxies_are_ignored(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    monkeypatch.setenv("ALL_PROXY", "http://proxy.invalid:3128")
    client = build_llm_client(_runtime("openai"), settings)
    try:
        assert client._http.trust_env is False  # type: ignore[attr-defined]
    finally:
        client.close()


@pytest.mark.parametrize(
    ("base_url", "addresses"),
    [
        ("https://llm.example.com/v1", ["10.0.0.5"]),
        ("https://llm.example.com/v1", ["93.184.216.34", "169.254.169.254"]),
        ("https://llm.example.com/v1", ["127.0.0.1"]),  # loopback only if configured as such
        ("https://llm.example.com/v1", ["::ffff:192.168.1.10"]),
        ("https://llm.example.com/v1", ["fd00::1"]),
    ],
)
def test_openai_compatible_refuses_non_public_resolved_addresses(
    settings: Settings, base_url: str, addresses: list[str]
) -> None:
    rec = Recorder(lambda _r: _openai_ok())
    client = _client(
        settings, "openai_compatible", rec, base_url=base_url, resolver=lambda _h, _p: addresses
    )
    with pytest.raises(LLMRequestError):
        client.complete_json(system="S", user="U", budget=_budget())
    assert rec.requests == []


def test_openai_compatible_loopback_config_is_allowed(settings: Settings) -> None:
    rec = Recorder(lambda _r: _openai_ok())
    client = _client(
        settings,
        "openai_compatible",
        rec,
        base_url="http://localhost:11434/v1",
        resolver=lambda _h, _p: ["127.0.0.1", "::1"],
    )
    assert client.complete_json(system="S", user="U", budget=_budget()) == '{"findings": []}'
    assert len(rec.requests) == 1


def test_openai_compatible_dns_failure_is_retried_then_transient(settings: Settings) -> None:
    calls: list[str] = []

    def failing(host: str, port: int) -> list[str]:
        calls.append(host)
        raise OSError("no such host")

    rec = Recorder(lambda _r: _openai_ok())
    client = _client(
        settings,
        "openai_compatible",
        rec,
        base_url="https://llm.example.com/v1",
        resolver=failing,
    )
    with pytest.raises(LLMTransientError):
        client.complete_json(system="S", user="U", budget=_budget())
    assert calls == ["llm.example.com"] * 3
    assert rec.requests == []
