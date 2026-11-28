"""LLM adapter interface: when it counts as configured, and how it fails when it is not."""

from __future__ import annotations

import pytest

from pipeline.config import Settings
from pipeline.llm import LLMError, LLMNotConfiguredError, get_client, is_configured


def _settings(env: pytest.MonkeyPatch, **values: str) -> Settings:
    for name, value in values.items():
        env.setenv(name, value)
    return Settings(_env_file=None)


def test_nothing_set_is_not_configured(clean_env: pytest.MonkeyPatch) -> None:
    assert not is_configured(_settings(clean_env))


@pytest.mark.parametrize(
    "values",
    [
        {"LLM_PROVIDER": "gemini", "LLM_MODEL": "m", "GEMINI_API_KEY": "k"},
        {"LLM_PROVIDER": "openai", "LLM_MODEL": "m", "OPENAI_API_KEY": "k"},
        {"LLM_PROVIDER": "vertex", "LLM_MODEL": "m", "GOOGLE_APPLICATION_CREDENTIALS": "/k.json"},
        {"LLM_PROVIDER": "vertex", "LLM_MODEL": "m", "GCP_SERVICE_ACCOUNT_JSON": "{}"},
    ],
)
def test_provider_with_its_credential_is_configured(
    clean_env: pytest.MonkeyPatch, values: dict[str, str]
) -> None:
    assert is_configured(_settings(clean_env, **values))


@pytest.mark.parametrize(
    "values",
    [
        # A provider without a model.
        {"LLM_PROVIDER": "gemini", "GEMINI_API_KEY": "k"},
        # A provider with another provider's key.
        {"LLM_PROVIDER": "gemini", "LLM_MODEL": "m", "OPENAI_API_KEY": "k"},
        {"LLM_PROVIDER": "openai", "LLM_MODEL": "m", "GEMINI_API_KEY": "k"},
        {"LLM_PROVIDER": "vertex", "LLM_MODEL": "m", "GEMINI_API_KEY": "k"},
        # A key without a provider.
        {"LLM_MODEL": "m", "GEMINI_API_KEY": "k"},
    ],
)
def test_incomplete_settings_are_not_configured(
    clean_env: pytest.MonkeyPatch, values: dict[str, str]
) -> None:
    assert not is_configured(_settings(clean_env, **values))


def test_get_client_without_settings_raises_a_catchable_error(
    clean_env: pytest.MonkeyPatch,
) -> None:
    # A build catches this and carries on with the committed data.
    with pytest.raises(LLMNotConfiguredError, match=r"\.env"):
        get_client(_settings(clean_env))
    assert issubclass(LLMNotConfiguredError, LLMError)


def test_providers_are_not_written_yet(clean_env: pytest.MonkeyPatch) -> None:
    settings = _settings(clean_env, LLM_PROVIDER="gemini", LLM_MODEL="m", GEMINI_API_KEY="k")

    with pytest.raises(NotImplementedError):
        get_client(settings)
