"""Shared test fixtures."""

from __future__ import annotations

from pathlib import Path

import pytest

from pipeline.config import Settings

_SETTING_ENV_VARS = [name.upper() for name in Settings.model_fields]


@pytest.fixture
def settings(clean_env: pytest.MonkeyPatch, tmp_path: Path) -> Settings:
    """Default settings with the data folder in a temporary directory."""
    return Settings(_env_file=None, data_dir=tmp_path / "data")


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """Remove every settings variable from the environment, so tests see only what they set."""
    for name in _SETTING_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch
