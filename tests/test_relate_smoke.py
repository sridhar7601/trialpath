"""Smoke test: the embedded Relate engine opens, writes and reads back a tiny graph."""

from __future__ import annotations

import re
import tomllib
from collections.abc import Iterator

import pytest
import relate

from pipeline.config import REPO_ROOT


@pytest.fixture
def conn() -> Iterator[relate.Connection]:
    connection = relate.connect(":memory:")
    try:
        yield connection
    finally:
        connection.close()


def test_create_two_nodes_and_a_relationship_then_query_back(conn: relate.Connection) -> None:
    created = conn.execute(
        "CREATE (:Trial {nct: $nct})-[:STUDIES]->(:Condition {meshId: $meshId, name: $name})",
        {"nct": "NCT00000001", "meshId": "D001943", "name": "Breast Neoplasms"},
    )
    assert created.stats["nodes_created"] == 2
    assert created.stats["relationships_created"] == 1

    row = conn.execute(
        "MATCH (t:Trial {nct: $nct})-[r:STUDIES]->(c:Condition) "
        "RETURN t.nct AS nct, type(r) AS rel, c.meshId AS meshId, c.name AS name",
        {"nct": "NCT00000001"},
    ).single()

    assert row["nct"] == "NCT00000001"
    assert row["rel"] == "STUDIES"
    assert row["meshId"] == "D001943"
    assert row["name"] == "Breast Neoplasms"


def test_memory_store_starts_empty(conn: relate.Connection) -> None:
    assert conn.execute("MATCH (n) RETURN count(n) AS n").single()["n"] == 0


def test_installed_engine_matches_the_pinned_release() -> None:
    # The CLI, relate-db and @relate/relate-wasm are pinned to one release (docs/VERSIONS.md).
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    pins = [
        match.group(1)
        for dep in pyproject["project"]["dependencies"]
        if (match := re.fullmatch(r"relate-db==(\S+)", dep))
    ]

    assert pins == [relate.__version__]
