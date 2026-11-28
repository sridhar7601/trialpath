"""Shared test fixtures."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator, Sequence
from pathlib import Path

import numpy as np
import pytest
import relate

from pipeline.config import REPO_ROOT, Settings
from pipeline.criteria_rules import TrialCriteria, parse_trial
from pipeline.embed import DIMENSIONS, Matrix
from pipeline.fetch_mesh import MeshTree
from pipeline.fetch_trials import Study, condition_mesh_ids
from pipeline.graph import load_seed
from pipeline.jsonio import read_json
from pipeline.lexicon import Lexicon
from pipeline.parse_criteria import ancestors
from pipeline.seed import build_seed_data, write_seed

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


@pytest.fixture(scope="session")
def lexicon(mesh_tree: MeshTree) -> Lexicon:
    """The vocabulary from the committed MeSH tree and the curated tables."""
    return Lexicon.from_files(mesh_tree.descriptors, REPO_ROOT / "data")


@pytest.fixture(scope="session")
def criteria20(
    studies20: list[Study], mesh_tree: MeshTree, lexicon: Lexicon
) -> dict[str, TrialCriteria]:
    """The 20 fixture trials parsed by the rule-based parser."""
    parsed = {}
    for study in studies20:
        nct = study["protocolSection"]["identificationModule"]["nctId"]
        text = study["protocolSection"]["eligibilityModule"]["eligibilityCriteria"]
        own = ancestors(condition_mesh_ids(study), mesh_tree.descriptors)
        parsed[nct] = parse_trial(nct, text, lexicon, own)
    return parsed


@pytest.fixture
def seed_dir(
    studies20: list[Study],
    mesh_tree: MeshTree,
    lexicon: Lexicon,
    criteria20: dict[str, TrialCriteria],
    embedder: FakeEmbedder,
    tmp_path: Path,
) -> Path:
    """A seed built from the 20 fixture trials."""
    data = build_seed_data(studies20, mesh_tree, embedder, None, lexicon, criteria20)
    out = tmp_path / "seed"
    write_seed(out, data, embedder_name=embedder.name, source={"test": True})
    return out


@pytest.fixture
def graph(seed_dir: Path) -> Iterator[relate.Connection]:
    """An in-memory store loaded with the 20 fixture trials."""
    connection = relate.connect(":memory:")
    try:
        load_seed(connection, seed_dir)
        yield connection
    finally:
        connection.close()
