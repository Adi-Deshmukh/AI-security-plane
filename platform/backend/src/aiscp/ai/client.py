"""Provider-agnostic LLM client over plain httpx (no vendor SDKs; quick task 261209-0o7).

Security rules enforced here:

* The API key is read with ``get_secret_value()`` only while building request headers. It is
  never logged, never put into an exception and never part of ``repr``.
* Redirects are never followed (``follow_redirects=False``), so a 3xx cannot bounce the key to
  another host. A 3xx is a request error.
* Environment proxy variables are ignored (``trust_env=False``): the key and repository code go
  only to the configured provider host, never through an implicit proxy (review WR-04).
* For ``openai_compatible`` the host is resolved before every attempt and refused when any
  address is private, link-local, reserved or otherwise non-global. A loopback address is allowed
  only when the configured host itself is a loopback name (review WR-04, settings BE-WR-03).
* Responses are streamed and refused above ``MAX_RESPONSE_BYTES``.
* Every call runs inside a ``CallBudget``: each HTTP attempt gets at most
  ``min(request_timeout, budget left)`` seconds of wall-clock time, backoff sleeps never outlive
  the budget, and a stop event short-circuits retries and backoff (review CR-02, WR-02).
* Exceptions carry fixed messages and an optional status code. They never include a response
  body, a URL or a header, and they are raised ``from None``.
"""

from __future__ import annotations

import email.utils
import ipaddress
import random
import socket
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final, Protocol
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from aiscp.ai.types import AiProviderRuntime
from aiscp.core.config import Settings
from aiscp.core.logging import get_logger
from aiscp.settings.schemas import LOOPBACK_HOSTS, validate_base_url

_log = get_logger(__name__)

MAX_RESPONSE_BYTES: Final = 1_048_576
MAX_RETRY_AFTER_SECONDS: Final = 30.0
# An attempt (or a backoff sleep followed by an attempt) is not started with less budget left.
MIN_ATTEMPT_SECONDS: Final = 1.0
ANTHROPIC_URL: Final = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION: Final = "2023-06-01"
ANTHROPIC_MAX_TOKENS: Final = 8192
PROVIDER_BASE_URLS: Final[Mapping[str, str]] = {
    "openai": "https://api.openai.com/v1",
    # Not configurable through the settings API today (review IN-04, documented in ADR 0007).
    "grok": "https://api.x.ai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
}

_RNG: Final = random.SystemRandom()

Resolver = Callable[[str, int], Sequence[str]]


class LLMError(Exception):
    """Base class. ``str()`` is always the fixed class message."""

    message: str = "AI provider request failed."

    def __init__(self, *, status_code: int | None = None) -> None:
        self.status_code = status_code
        super().__init__(self.message)

    def __repr__(self) -> str:
        return f"{type(self).__name__}(status_code={self.status_code!r})"


class LLMAuthError(LLMError):
    message = "AI provider rejected the API key."


class LLMTransientError(LLMError):
    message = "AI provider was unavailable after retries."


class LLMRequestError(LLMError):
    message = "AI provider request was refused or invalid."


class LLMMalformedResponseError(LLMError):
    message = "AI provider returned a malformed response."


class LLMBudgetExhaustedError(LLMError):
    message = "AI analysis time budget was exhausted."


class LLMCancelledError(LLMError):
    message = "AI analysis was stopped."


def _monotonic() -> float:
    return time.monotonic()


@dataclass(frozen=True, slots=True)
class CallBudget:
    """Wall-clock limits for one analysis call: every attempt, backoff sleep and retry.

    ``deadline`` is an absolute value of ``clock``. ``stop`` (when given) is set by the caller to
    abandon the call; the client checks it before every attempt, during response streaming and
    instead of sleeping.
    """

    request_timeout: float
    deadline: float
    clock: Callable[[], float] = field(default=_monotonic)
    stop: threading.Event | None = None

    @classmethod
    def starting_now(
        cls, request_timeout: float, total_seconds: float, *, stop: threading.Event | None = None
    ) -> CallBudget:
        return cls(
            request_timeout=request_timeout, deadline=_monotonic() + total_seconds, stop=stop
        )

    def remaining(self) -> float:
        return self.deadline - self.clock()

    def stopped(self) -> bool:
        return self.stop is not None and self.stop.is_set()

    def check(self) -> None:
        """Raise when stopped or when too little budget is left to start an attempt."""
        if self.stopped():
            raise LLMCancelledError()
        if self.remaining() < MIN_ATTEMPT_SECONDS:
            raise LLMBudgetExhaustedError()


class LLMClient(Protocol):
    provider: str
    model: str

    def complete_json(self, *, system: str, user: str, budget: CallBudget) -> str: ...

    def close(self) -> None: ...


class _OAMessage(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore")
    content: str


class _OAChoice(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore")
    message: _OAMessage


class _OAEnvelope(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore")
    choices: list[_OAChoice] = Field(min_length=1)


class _AnthropicBlock(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore")
    type: str
    text: str | None = None


class _AnthropicEnvelope(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore")
    content: list[_AnthropicBlock]


class _AttemptTimedOut(Exception):
    """Internal: one attempt exceeded its wall-clock limit while streaming (retryable)."""


class _HostUnresolved(Exception):
    """Internal: DNS resolution failed for the provider host (retryable)."""


def _parse_retry_after(value: str | None) -> float | None:
    if value is None:
        return None
    value = value.strip()
    seconds: float | None
    try:
        seconds = float(int(value))
    except ValueError:
        try:
            parsed = email.utils.parsedate_to_datetime(value)
        except TypeError, ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        seconds = (parsed - datetime.now(UTC)).total_seconds()
    return min(max(seconds, 0.0), MAX_RETRY_AFTER_SECONDS)


def equal_jitter(cap: float) -> float:
    """Backoff in ``[cap / 2, cap]`` so concurrent workers do not retry in lockstep (IN-03)."""
    return cap / 2 + _RNG.uniform(0.0, cap / 2)


def _system_resolver(host: str, port: int) -> Sequence[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


def check_resolved_host(host: str, port: int, resolver: Resolver) -> None:
    """Refuse a host that resolves to any non-public address (WR-04).

    A loopback address is allowed only when ``host`` is itself a loopback name or literal, which
    is what the operator explicitly configured. Raises ``LLMRequestError`` when refused and
    ``_HostUnresolved`` when resolution fails.
    """
    try:
        addresses = resolver(host, port)
    except OSError:
        raise _HostUnresolved from None
    if not addresses:
        raise _HostUnresolved
    loopback_configured = host.lower().removesuffix(".") in LOOPBACK_HOSTS
    for raw in addresses:
        try:
            ip = ipaddress.ip_address(raw.split("%", 1)[0])
        except ValueError:
            raise LLMRequestError() from None
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        if ip.is_loopback:
            if not loopback_configured:
                raise LLMRequestError()
            continue
        if not ip.is_global or ip.is_multicast:
            raise LLMRequestError()


class _BaseClient:
    provider: str
    model: str

    def __init__(
        self,
        *,
        provider: str,
        model: str,
        api_key: SecretStr,
        settings: Settings,
        transport: httpx.BaseTransport | None,
        sleep: Callable[[float], None] | None,
        jitter: Callable[[float], float],
        host_guard: Callable[[], None] | None = None,
    ) -> None:
        self.provider = provider
        self.model = model
        self._api_key = api_key
        self._max_retries = settings.scan_ai_max_retries
        self._sleep = sleep
        self._jitter = jitter
        self._host_guard = host_guard
        self._http = httpx.Client(
            follow_redirects=False,
            trust_env=False,
            timeout=float(settings.scan_ai_request_timeout_seconds),
            transport=transport,
        )

    def __repr__(self) -> str:
        return f"{type(self).__name__}(provider={self.provider!r}, model={self.model!r})"

    __str__ = __repr__

    def close(self) -> None:
        self._http.close()

    def _headers(self) -> dict[str, str]:  # pragma: no cover - overridden
        raise NotImplementedError

    def _read_bounded(
        self, response: httpx.Response, budget: CallBudget, attempt_deadline: float
    ) -> bytes:
        declared = response.headers.get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > MAX_RESPONSE_BYTES:
            raise LLMRequestError(status_code=response.status_code)
        chunks: list[bytes] = []
        total = 0
        for chunk in response.iter_bytes():
            # httpx timeouts are per operation; a slowly trickling body is cut off here.
            if budget.stopped():
                raise LLMCancelledError()
            if budget.clock() > attempt_deadline:
                raise _AttemptTimedOut
            total += len(chunk)
            if total > MAX_RESPONSE_BYTES:
                raise LLMRequestError(status_code=response.status_code)
            chunks.append(chunk)
        return b"".join(chunks)

    def _log_failure(
        self, event: str, *, attempt: int, status_code: int | None, error: str
    ) -> None:
        _log.warning(
            event,
            provider=self.provider,
            model=self.model,
            status_code=status_code,
            attempt=attempt,
            error_class=error,
        )

    def _wait(self, delay: float, budget: CallBudget) -> None:
        if self._sleep is not None:
            self._sleep(delay)
        elif budget.stop is not None:
            budget.stop.wait(delay)
        else:
            time.sleep(delay)

    def _post_with_retries(self, url: str, body: Mapping[str, Any], budget: CallBudget) -> bytes:
        attempt = 0
        while True:
            budget.check()
            limit = min(budget.request_timeout, budget.remaining())
            attempt_deadline = budget.clock() + limit
            status_code: int | None = None
            retry_after: float | None = None
            try:
                if self._host_guard is not None:
                    self._host_guard()
                with self._http.stream(
                    "POST",
                    url,
                    json=dict(body),
                    headers=self._headers(),
                    timeout=httpx.Timeout(limit),
                ) as response:
                    status_code = response.status_code
                    if 200 <= status_code < 300:
                        return self._read_bounded(response, budget, attempt_deadline)
                    if status_code in (401, 403):
                        self._log_failure(
                            "ai.request.auth_failed",
                            attempt=attempt,
                            status_code=status_code,
                            error="LLMAuthError",
                        )
                        raise LLMAuthError(status_code=status_code)
                    if status_code != 429 and status_code < 500:
                        self._log_failure(
                            "ai.request.refused",
                            attempt=attempt,
                            status_code=status_code,
                            error="LLMRequestError",
                        )
                        raise LLMRequestError(status_code=status_code)
                    retry_after = _parse_retry_after(response.headers.get("retry-after"))
                    error_name = "HTTPStatus"
            except httpx.TransportError as exc:  # includes every httpx timeout
                error_name = type(exc).__name__
            except _AttemptTimedOut:
                error_name = "AttemptTimedOut"
            except _HostUnresolved:
                error_name = "HostUnresolved"
            except httpx.HTTPError as exc:
                # DecodingError, StreamError, ...: not retryable, never an unhandled crash (WR-01).
                self._log_failure(
                    "ai.request.refused",
                    attempt=attempt,
                    status_code=status_code,
                    error=type(exc).__name__,
                )
                raise LLMRequestError(status_code=status_code) from None
            if attempt >= self._max_retries:
                self._log_failure(
                    "ai.request.gave_up",
                    attempt=attempt,
                    status_code=status_code,
                    error=error_name,
                )
                raise LLMTransientError(status_code=status_code) from None
            delay = retry_after if retry_after is not None else self._jitter(float(2**attempt))
            if delay + MIN_ATTEMPT_SECONDS > budget.remaining():
                self._log_failure(
                    "ai.request.budget_exhausted",
                    attempt=attempt,
                    status_code=status_code,
                    error=error_name,
                )
                raise LLMBudgetExhaustedError(status_code=status_code) from None
            self._log_failure(
                "ai.request.retry", attempt=attempt, status_code=status_code, error=error_name
            )
            self._wait(delay, budget)
            attempt += 1


class OpenAIChatClient(_BaseClient):
    """OpenAI-style Chat Completions (OpenAI, Gemini OpenAI endpoint, compatible)."""

    def __init__(self, *, base_url: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        stripped = base_url.rstrip("/")
        self._url = (
            stripped if stripped.endswith("/chat/completions") else f"{stripped}/chat/completions"
        )
        # Set after a provider rejects response_format/temperature with HTTP 400/422; sticky so
        # later files do not pay for a failed first request again.
        self._compat = False

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key.get_secret_value()}",
            "Content-Type": "application/json",
        }

    def _body(self, system: str, user: str, *, compat: bool) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        if not compat:
            body["temperature"] = 0
            body["response_format"] = {"type": "json_object"}
        return body

    def complete_json(self, *, system: str, user: str, budget: CallBudget) -> str:
        try:
            raw = self._post_with_retries(
                self._url, self._body(system, user, compat=self._compat), budget
            )
        except LLMRequestError as exc:
            if exc.status_code not in (400, 422) or self._compat:
                raise
            raw = self._post_with_retries(self._url, self._body(system, user, compat=True), budget)
            self._compat = True
        try:
            envelope = _OAEnvelope.model_validate_json(raw)
        except ValidationError:
            raise LLMMalformedResponseError() from None
        return envelope.choices[0].message.content


class AnthropicMessagesClient(_BaseClient):
    """Anthropic Messages API."""

    def _headers(self) -> dict[str, str]:
        return {
            "x-api-key": self._api_key.get_secret_value(),
            "anthropic-version": ANTHROPIC_VERSION,
            "Content-Type": "application/json",
        }

    def complete_json(self, *, system: str, user: str, budget: CallBudget) -> str:
        body = {
            "model": self.model,
            "max_tokens": ANTHROPIC_MAX_TOKENS,
            "temperature": 0,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        raw = self._post_with_retries(ANTHROPIC_URL, body, budget)
        try:
            envelope = _AnthropicEnvelope.model_validate_json(raw)
        except ValidationError:
            raise LLMMalformedResponseError() from None
        texts = [b.text for b in envelope.content if b.type == "text" and b.text is not None]
        if not texts:
            raise LLMMalformedResponseError()
        return "".join(texts)


def build_llm_client(
    runtime: AiProviderRuntime,
    settings: Settings,
    *,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] | None = None,
    jitter: Callable[[float], float] = equal_jitter,
    resolver: Resolver = _system_resolver,
) -> LLMClient:
    """Build the client for ``runtime.provider``.

    ``sleep`` overrides the backoff wait (tests); by default the client waits on the budget's
    stop event so a stop interrupts backoff immediately.

    Raises:
        LLMRequestError: unknown provider, or an unsafe/missing ``openai_compatible`` base URL.
    """
    common: dict[str, Any] = {
        "provider": runtime.provider,
        "model": runtime.model,
        "api_key": runtime.api_key,
        "settings": settings,
        "transport": transport,
        "sleep": sleep,
        "jitter": jitter,
    }
    if runtime.provider == "anthropic":
        return AnthropicMessagesClient(**common)
    if runtime.provider in PROVIDER_BASE_URLS:
        return OpenAIChatClient(base_url=PROVIDER_BASE_URLS[runtime.provider], **common)
    if runtime.provider == "openai_compatible":
        if runtime.base_url is None:
            raise LLMRequestError()
        try:
            base_url = validate_base_url(runtime.base_url)
        except ValueError:
            raise LLMRequestError() from None
        parts = urlsplit(base_url)
        host = parts.hostname or ""
        port = parts.port or (443 if parts.scheme.lower() == "https" else 80)

        def guard() -> None:
            try:
                check_resolved_host(host, port, resolver)
            except LLMRequestError:
                _log.warning(
                    "ai.request.host_refused", provider=runtime.provider, model=runtime.model
                )
                raise

        return OpenAIChatClient(base_url=base_url, host_guard=guard, **common)
    raise LLMRequestError()
