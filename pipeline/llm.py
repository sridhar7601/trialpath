"""Provider-agnostic LLM adapter.

Interface only for now: the providers (gemini, openai, vertex), the on-disk cache and the
retries are written in P3. Callers depend on ``LLMClient`` and never on a provider SDK.
"""

from __future__ import annotations

from typing import Protocol, TypeVar

from pydantic import BaseModel

from pipeline.config import Settings, get_settings

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    """An LLM call failed after retries, or returned output that does not fit the schema."""


class LLMNotConfiguredError(LLMError):
    """No provider, model or credential is set. Callers fall back to the committed data."""


class LLMClient(Protocol):
    """One structured-output call: text in, a validated Pydantic model out."""

    provider: str
    model: str

    def complete(self, *, system: str, user: str, schema: type[T]) -> T:
        """Return the model's answer parsed and validated as ``schema``."""
        ...


def is_configured(settings: Settings) -> bool:
    """True when a provider, a model and that provider's credential are all set."""
    if settings.llm_provider is None or not settings.llm_model:
        return False
    if settings.llm_provider == "gemini":
        return settings.gemini_api_key is not None
    if settings.llm_provider == "openai":
        return settings.openai_api_key is not None
    return (
        settings.google_application_credentials is not None
        or settings.gcp_service_account_json is not None
    )


def get_client(settings: Settings | None = None) -> LLMClient:
    """The client for the configured provider.

    Raises ``LLMNotConfiguredError`` when nothing usable is set, so a build can carry on
    with the committed data instead of stopping.
    """
    settings = settings or get_settings()
    if not is_configured(settings):
        raise LLMNotConfiguredError(
            "No LLM is configured. Set LLM_PROVIDER, LLM_MODEL and that provider's "
            "credential in .env (see .env.example)."
        )
    raise NotImplementedError("LLM providers are implemented in P3.")
