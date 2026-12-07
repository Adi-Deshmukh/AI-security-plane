"""Redaction processor and free-text masking (D-11, T-01-06).

Fake secrets are assembled at runtime so the repository never contains token-shaped literals.
"""

from typing import Any

import pytest

from aiscp.core.redaction import MAX_DEPTH, REDACTED, redact_event, redact_text

GHP = "ghp_" + "A1b2C3d4E5" * 4
GHS = "ghs_" + "Z9y8X7w6V5" * 4
GITHUB_PAT = "github_pat_" + "11ABCDEFG0_" + "x" * 30
SK_ANT = "sk-ant-" + "api03-" + "Q" * 40
SK = "sk-" + "proj-" + "abc123DEF456" * 2
AIZA = "AIza" + "SyA-" + "k" * 31
BEARER_TOKEN = "eyJhbGciOiJIUzI1NiJ9.payload.sig_-~+/="

ALL_TOKENS = [GHP, GHS, GITHUB_PAT, SK_ANT, SK, AIZA]


def _redact(event: dict[str, Any]) -> dict[str, Any]:
    return redact_event(None, "info", event)


# --- key rule -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "key",
    [
        "password",
        "passwd",
        "token",
        "access_token",
        "secret",
        "client_secret",
        "api_key",
        "apikey",
        "api-key",
        "Authorization",
        "cookie",
        "Set-Cookie",
        "csrf",
        "x_csrf_token",
        "private_key",
        "encryption_keys",
        "session_secret",
        "AISCP_SESSION_SECRET",
        "credential",
    ],
)
def test_sensitive_keys_are_masked_case_insensitively(key: str) -> None:
    out = _redact({"event": "e", key: "plain-value"})
    assert out[key] == REDACTED
    assert out["event"] == "e"


def test_key_rule_is_substring_based_and_masks_non_string_values() -> None:
    # Documented behaviour: the key rule is a case-insensitive substring match, so a counter
    # named token_count is masked too. This is deliberate: false positives are cheaper than leaks.
    out = _redact({"token_count": 3, "password": None, "secret": {"nested": "x"}})
    assert out == {"token_count": REDACTED, "password": REDACTED, "secret": REDACTED}


def test_non_sensitive_keys_are_untouched() -> None:
    event = {"event": "login", "user_id": "abc", "count": 3, "ok": True, "ratio": 0.5, "x": None}
    assert _redact(event) == event


def test_nested_dicts_lists_and_tuples_are_walked() -> None:
    event = {
        "event": "call",
        "request": {
            "headers": {"Authorization": "Bearer abc", "Accept": "json"},
            "items": [{"api_key": "k"}, ("free text " + GHP, {"password": "p"})],
        },
    }
    out = _redact(event)
    headers = out["request"]["headers"]
    assert headers == {"Authorization": REDACTED, "Accept": "json"}
    items = out["request"]["items"]
    assert items[0] == {"api_key": REDACTED}
    assert isinstance(items[1], tuple)
    assert items[1][0] == f"free text {REDACTED}"
    assert items[1][1] == {"password": REDACTED}


def test_input_event_dict_is_not_mutated() -> None:
    event = {"event": "x", "password": "p", "nested": {"token": "t"}}
    _redact(event)
    assert event == {"event": "x", "password": "p", "nested": {"token": "t"}}


def test_depth_is_bounded_and_deep_values_are_masked_not_leaked() -> None:
    deep: dict[str, Any] = {"leaf": "visible " + GHP}
    for _ in range(MAX_DEPTH + 5):
        deep = {"level": deep}
    out = _redact({"event": "deep", "data": deep})
    text = repr(out)
    assert GHP not in text
    assert "visible" not in text
    assert REDACTED in text


def test_self_referencing_structures_do_not_recurse_forever() -> None:
    loop: list[Any] = ["a"]
    loop.append(loop)
    out = _redact({"event": "loop", "data": loop})
    assert out["data"][0] == "a"


def test_unknown_objects_are_stringified_then_redacted() -> None:
    class Carrier:
        def __str__(self) -> str:
            return f"carrier holding {SK_ANT}"

    out = _redact({"event": "obj", "thing": Carrier()})
    assert out["thing"] == f"carrier holding {REDACTED}"


# --- value patterns -----------------------------------------------------------------------


@pytest.mark.parametrize("token", ALL_TOKENS)
def test_token_patterns_are_masked_in_free_text(token: str) -> None:
    text = f"request failed for {token} at step 2"
    out = redact_text(text)
    assert token not in out
    assert out == f"request failed for {REDACTED} at step 2"


@pytest.mark.parametrize("token", ALL_TOKENS)
def test_token_patterns_are_masked_in_event_values(token: str) -> None:
    out = _redact({"event": f"saw {token}", "url": f"https://h/x?k={token}"})
    assert token not in repr(out)


def test_sk_ant_is_masked_whole_not_partially() -> None:
    out = redact_text(f"key={SK_ANT};")
    assert out == f"key={REDACTED};"


def test_bearer_tokens_are_masked_keeping_the_scheme() -> None:
    out = redact_text(f"header was Bearer {BEARER_TOKEN} end")
    assert BEARER_TOKEN not in out
    assert out == f"header was Bearer {REDACTED} end"
    assert redact_text(f"bearer {BEARER_TOKEN}") == f"bearer {REDACTED}"


def test_url_userinfo_passwords_are_masked() -> None:
    out = redact_text("cannot connect to postgresql+psycopg://aiscp:hunter2@127.0.0.1:5432/aiscp")
    assert "hunter2" not in out
    assert out == f"cannot connect to postgresql+psycopg://aiscp:{REDACTED}@127.0.0.1:5432/aiscp"


def test_short_or_embedded_lookalikes_are_not_masked() -> None:
    # Too short to be a real token, or embedded in a longer word (task-..., risk-...).
    samples = [
        "ghp_short",
        "sk-tooShort",
        "task-0123456789abcdefghij",
        "risk-0123456789abcdefghij",
        "AIza-short",
        "Bearer",
    ]
    for sample in samples:
        assert redact_text(sample) == sample


def test_redact_text_never_reveals_what_was_masked() -> None:
    out = redact_text(f"{GHP} {SK}")
    assert out == f"{REDACTED} {REDACTED}"
    for fragment in (GHP[4:12], SK[3:12]):
        assert fragment not in out
