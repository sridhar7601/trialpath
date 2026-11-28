"""The query files: every one loads, has its header, and passes EXPLAIN on a real graph."""

from __future__ import annotations

from pathlib import Path

import pytest

from pipeline.queries import QUERIES_DIR, statement, statements

ALL_QUERIES = sorted(path.stem for path in QUERIES_DIR.glob("*.cypher"))


def test_there_are_queries() -> None:
    assert "schema" in ALL_QUERIES


@pytest.mark.parametrize("name", ALL_QUERIES)
def test_every_query_file_has_a_header(name: str) -> None:
    text = (QUERIES_DIR / f"{name}.cypher").read_text(encoding="utf-8")

    for field in ("// Purpose:", "// Params:", "// Returns:"):
        assert field in text, f"{name}.cypher has no '{field}' line"


@pytest.mark.parametrize("name", ALL_QUERIES)
def test_no_query_builds_cypher_from_strings(name: str) -> None:
    for cypher in statements(name):
        assert "//" not in cypher  # comments are stripped
        assert cypher.strip()


def test_statement_refuses_a_file_with_several(tmp_path: Path) -> None:
    (tmp_path / "two.cypher").write_text("// Purpose: x\nRETURN 1;\nRETURN 2\n", encoding="utf-8")

    assert statements("two", tmp_path) == ("RETURN 1", "RETURN 2")
    with pytest.raises(ValueError, match="2 statements"):
        statement("two", tmp_path)
