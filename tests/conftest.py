"""Shared test fixtures."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pytest

from pipeline.config import REPO_ROOT, Settings
from pipeline.embed import DIMENSIONS, Matrix
from pipeline.fetch_mesh import MeshTree
from pipeline.fetch_trials import Study
from pipeline.jsonio import read_json

FIXTURES = Path(__file__).parent / "fixtures"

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


class FakeEmbedder:
    """Unit vectors derived from a hash of the text: stable, and no model download."""

    name = "fake-embedder"

    def __init__(self) -> None:
        self.calls = 0

    def encode(self, texts: Sequence[str]) -> Matrix:
        self.calls += len(texts)
        rows = []
        for text in texts:
            seed = int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "big")
            vector = np.random.default_rng(seed).normal(size=DIMENSIONS)
            rows.append(vector / np.linalg.norm(vector))
        return np.asarray(rows, dtype=np.float32)


@pytest.fixture
def embedder() -> FakeEmbedder:
    return FakeEmbedder()


@pytest.fixture(scope="session")
def studies20() -> list[Study]:
    """Twenty real studies from the snapshot (at most three sites each)."""
    loaded: list[Study] = json.loads((FIXTURES / "trials20.json").read_text(encoding="utf-8"))
    return loaded


@pytest.fixture(scope="session")
def mesh_tree() -> MeshTree:
    """The committed MeSH tree."""
    return MeshTree.model_validate(read_json(REPO_ROOT / "data" / "mesh_tree.json"))
