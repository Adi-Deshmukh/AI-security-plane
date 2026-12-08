"""Settings request/response schemas (D-21, D-22, D-23)."""

from typing import Any

import pytest
from pydantic import BaseModel, SecretStr, ValidationError

from aiscp.settings.schemas import (
    AIProviderConfigOut,
    AIProviderConfigUpdate,
    CredentialMetadata,
    CredentialPut,
    ScanningPreferencesOut,
    ScanningPreferencesUpdate,
    SettingsOverview,
)

CANARY = "sk-CANARY_schema_5e1d2c3b4a"


def _ai(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {"provider": "openai", "model": "gpt-5", "base_url": None}
    data.update(overrides)
    return data


def _scan(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "min_severity": "medium",
        "enabled_categories": ["sast", "secrets"],
        "excluded_globs": ["vendor/**"],
        "max_file_size_kb": 2048,
    }
    data.update(overrides)
    return data


# --- CredentialPut -------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["", "   ", "\t\n"])
def test_blank_credential_is_valid_and_means_unchanged(value: str) -> None:
    put = CredentialPut.model_validate({"value": value})
    assert put.value.get_secret_value() == ""


def test_credential_is_stripped() -> None:
    put = CredentialPut.model_validate({"value": f"  {CANARY}\n"})
    assert put.value.get_secret_value() == CANARY


def test_credential_max_length() -> None:
    assert len(CredentialPut.model_validate({"value": "x" * 4096}).value.get_secret_value()) == 4096
    with pytest.raises(ValidationError):
        CredentialPut.model_validate({"value": "x" * 4097})


def test_credential_rejects_extra_fields() -> None:
    with pytest.raises(ValidationError):
        CredentialPut.model_validate({"value": CANARY, "kind": "github_pat"})


def test_credential_validation_error_does_not_echo_value() -> None:
    with pytest.raises(ValidationError) as excinfo:
        CredentialPut.model_validate({"value": CANARY + "x" * 4096})
    assert CANARY not in str(excinfo.value)
    assert CANARY not in repr(excinfo.value.errors())
    assert CANARY not in excinfo.value.json()


def test_ai_api_key_validation_error_does_not_echo_value() -> None:
    with pytest.raises(ValidationError) as excinfo:
        AIProviderConfigUpdate.model_validate(_ai(api_key=CANARY + "k" * 4096))
    assert CANARY not in str(excinfo.value)
    assert CANARY not in repr(excinfo.value.errors())
    assert CANARY not in excinfo.value.json()


def test_credential_repr_hides_value() -> None:
    put = CredentialPut(value=SecretStr(CANARY))
    assert CANARY not in repr(put)
    assert CANARY not in put.model_dump_json()


# --- AIProviderConfigUpdate ----------------------------------------------------------------


def test_openai_compatible_requires_base_url() -> None:
    with pytest.raises(ValidationError):
        AIProviderConfigUpdate.model_validate(_ai(provider="openai_compatible", base_url=None))


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:11434/v1",
        "http://127.0.0.1:1234",
        "http://[::1]:8080/v1",
        "https://api.example.com/v1",
        "HTTPS://API.EXAMPLE.COM/v1",
        "https://localhost:8443/v1",
        "https://127.0.0.1:8443/v1",
        "https://[::1]/v1",
        "https://8.8.8.8/v1",
    ],
)
def test_accepted_base_urls(url: str) -> None:
    data = AIProviderConfigUpdate.model_validate(_ai(provider="openai_compatible", base_url=url))
    assert data.base_url == url


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com",
        "http://localhost.evil.com",
        "http://10.0.0.5:8000",
        "https://u:p@host.example.com",
        "https://user@host.example.com",
        "https://host.example.com/v1#frag",
        "https://host .example.com",
        " https://host.example.com",
        "https://host.example.com/\n",
        "ftp://host.example.com",
        "file:///etc/passwd",
        "https://",
        "https://host.example.com:99999",
        "localhost:11434",
        "",
        # BE-WR-04: query strings (a key-in-URL would be stored and echoed in plaintext).
        "https://generativelanguage.example.com/v1?key=AIzaSyA-not-a-real-key-0123456789abcd",
        "https://api.example.com/v1?",
        "https://api.example.com/v1?x=1",
        "http://localhost:11434/v1?token=abc",
        # BE-WR-03: private, link-local, metadata, shared and unspecified IP literals.
        "https://169.254.169.254/latest/meta-data",
        "https://169.254.169.254./",
        "https://10.0.0.5/v1",
        "https://172.16.0.1/v1",
        "https://192.168.1.10/v1",
        "https://100.100.100.200/v1",
        "https://0.0.0.0/v1",
        "https://[::]/v1",
        "https://[fe80::1]/v1",
        "https://[fd00:ec2::254]/v1",
        "https://[::ffff:169.254.169.254]/v1",
        "https://[::ffff:10.0.0.1]/v1",
        "https://224.0.0.1/v1",
        # Non-canonical numeric hosts that resolvers turn into IP addresses.
        "https://2852039166/v1",
        "https://0xa9.0xfe.0xa9.0xfe/v1",
        "https://0251.0376.0251.0376/v1",
        "https://169.254.43518/v1",
    ],
)
def test_rejected_base_urls(url: str) -> None:
    with pytest.raises(ValidationError):
        AIProviderConfigUpdate.model_validate(_ai(provider="openai_compatible", base_url=url))


def test_base_url_optional_for_other_providers_but_still_validated() -> None:
    assert AIProviderConfigUpdate.model_validate(_ai(provider="anthropic")).base_url is None
    ok = AIProviderConfigUpdate.model_validate(
        _ai(provider="gemini", base_url="https://proxy.example.com")
    )
    assert ok.base_url == "https://proxy.example.com"
    with pytest.raises(ValidationError):
        AIProviderConfigUpdate.model_validate(_ai(base_url="http://example.com"))


@pytest.mark.parametrize("provider", ["openai", "anthropic", "gemini", "openai_compatible"])
def test_known_providers(provider: str) -> None:
    data = AIProviderConfigUpdate.model_validate(
        _ai(provider=provider, base_url="https://api.example.com")
    )
    assert data.provider == provider


def test_unknown_provider_rejected() -> None:
    with pytest.raises(ValidationError):
        AIProviderConfigUpdate.model_validate(_ai(provider="mistral"))


@pytest.mark.parametrize("model", ["", "   ", "m" * 201])
def test_model_length(model: str) -> None:
    with pytest.raises(ValidationError):
        AIProviderConfigUpdate.model_validate(_ai(model=model))


def test_model_is_stripped_and_200_chars_accepted() -> None:
    assert AIProviderConfigUpdate.model_validate(_ai(model="  gpt-5  ")).model == "gpt-5"
    assert len(AIProviderConfigUpdate.model_validate(_ai(model="m" * 200)).model) == 200


def test_ai_update_rejects_extra_fields() -> None:
    with pytest.raises(ValidationError):
        AIProviderConfigUpdate.model_validate(_ai(temperature=0.2))


def test_ai_update_api_key_optional_and_hidden() -> None:
    assert AIProviderConfigUpdate.model_validate(_ai()).api_key is None
    data = AIProviderConfigUpdate.model_validate(_ai(api_key=CANARY))
    assert data.api_key is not None
    assert data.api_key.get_secret_value() == CANARY
    assert CANARY not in repr(data)
    with pytest.raises(ValidationError):
        AIProviderConfigUpdate.model_validate(_ai(api_key="k" * 4097))


# --- ScanningPreferencesUpdate -------------------------------------------------------------


def test_valid_scanning_update() -> None:
    data = ScanningPreferencesUpdate.model_validate(_scan())
    assert data.min_severity == "medium"
    assert data.enabled_categories == ["sast", "secrets"]


def test_fifty_globs_accepted_fifty_one_rejected() -> None:
    globs = [f"dir{i}/**" for i in range(50)]
    assert len(ScanningPreferencesUpdate.model_validate(_scan(excluded_globs=globs)).excluded_globs)
    with pytest.raises(ValidationError):
        ScanningPreferencesUpdate.model_validate(_scan(excluded_globs=[*globs, "extra/**"]))


@pytest.mark.parametrize("glob", ["", "g" * 257, "bad\x00glob"])
def test_invalid_glob_rejected(glob: str) -> None:
    with pytest.raises(ValidationError):
        ScanningPreferencesUpdate.model_validate(_scan(excluded_globs=[glob]))


@pytest.mark.parametrize("size", [0, 10241, -1])
def test_max_file_size_out_of_range(size: int) -> None:
    with pytest.raises(ValidationError):
        ScanningPreferencesUpdate.model_validate(_scan(max_file_size_kb=size))


@pytest.mark.parametrize("size", [1, 10240])
def test_max_file_size_bounds_accepted(size: int) -> None:
    assert ScanningPreferencesUpdate.model_validate(_scan(max_file_size_kb=size))


def test_duplicate_categories_rejected() -> None:
    with pytest.raises(ValidationError):
        ScanningPreferencesUpdate.model_validate(_scan(enabled_categories=["sast", "sast"]))


def test_unknown_category_rejected() -> None:
    with pytest.raises(ValidationError):
        ScanningPreferencesUpdate.model_validate(_scan(enabled_categories=["dast"]))


def test_unknown_severity_rejected() -> None:
    with pytest.raises(ValidationError):
        ScanningPreferencesUpdate.model_validate(_scan(min_severity="severe"))


def test_scanning_update_rejects_extra_fields() -> None:
    with pytest.raises(ValidationError):
        ScanningPreferencesUpdate.model_validate(_scan(depth=3))


# --- Response schemas ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "schema",
    [CredentialMetadata, AIProviderConfigOut, ScanningPreferencesOut, SettingsOverview],
)
def test_response_schemas_have_no_secret_fields(schema: type[BaseModel]) -> None:
    fields = set(schema.model_fields)
    for forbidden in ("value", "api_key", "ciphertext", "nonce", "key_id", "secret", "token"):
        assert forbidden not in fields


def test_credential_metadata_fields() -> None:
    assert set(CredentialMetadata.model_fields) == {"kind", "configured", "status", "updated_at"}
