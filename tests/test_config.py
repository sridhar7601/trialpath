"""Settings: defaults, environment overrides, and secrets that stay out of logs."""

from __future__ import annotations

from pathlib import Path

import pytest

from pipeline.config import REPO_ROOT, Settings


def test_defaults_need_no_environment(clean_env: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None)

    assert settings.llm_provider is None
    assert settings.llm_model is None
    assert settings.gemini_api_key is None
    assert settings.openai_api_key is None
    assert settings.google_application_credentials is None
    assert settings.google_cloud_location == "global"
    assert settings.data_dir == REPO_ROOT / "data"
    assert settings.queries_dir == REPO_ROOT / "queries"


def test_derived_paths_follow_data_dir(clean_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    clean_env.setenv("DATA_DIR", str(tmp_path))
    settings = Settings(_env_file=None)

    assert settings.raw_dir == tmp_path / "raw"
    assert settings.llm_cache_dir == tmp_path / "cache" / "llm"
    assert settings.graph_path == tmp_path / "trialpath.rl"


def test_environment_overrides(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("LLM_PROVIDER", "vertex")
    clean_env.setenv("LLM_MODEL", "some-model")
    clean_env.setenv("GOOGLE_APPLICATION_CREDENTIALS", "/outside/the/repo/key.json")
    clean_env.setenv("GOOGLE_CLOUD_PROJECT", "some-project")
    settings = Settings(_env_file=None)

    assert settings.llm_provider == "vertex"
    assert settings.llm_model == "some-model"
    assert settings.google_application_credentials == Path("/outside/the/repo/key.json")
    assert settings.google_cloud_project == "some-project"


def test_empty_values_count_as_unset(clean_env: pytest.MonkeyPatch) -> None:
    # .env.example ships with empty values; copying it unchanged must not break anything.
    clean_env.setenv("LLM_PROVIDER", "")
    clean_env.setenv("GEMINI_API_KEY", "")
    settings = Settings(_env_file=None)

    assert settings.llm_provider is None
    assert settings.gemini_api_key is None


def test_unknown_provider_is_rejected(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("LLM_PROVIDER", "not-a-provider")

    with pytest.raises(ValueError, match="llm_provider"):
        Settings(_env_file=None)


def test_keys_do_not_appear_in_repr(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("GEMINI_API_KEY", "super-secret-value")
    settings = Settings(_env_file=None)

    assert settings.gemini_api_key is not None
    assert settings.gemini_api_key.get_secret_value() == "super-secret-value"
    assert "super-secret-value" not in repr(settings)
