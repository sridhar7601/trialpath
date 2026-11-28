"""Load Cypher from ``queries/*.cypher``, the single source of every query.

Python, the web app and the agent skill all read the same files, so a query is written
once. A file holds a header comment and one statement, or several separated by ``;``.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

from pipeline.config import REPO_ROOT

QUERIES_DIR = REPO_ROOT / "queries"


@cache
def statements(name: str, queries_dir: Path = QUERIES_DIR) -> tuple[str, ...]:
    """The statements of ``queries/<name>.cypher``, without comment lines."""
    text = (queries_dir / f"{name}.cypher").read_text(encoding="utf-8")
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("//"))
    return tuple(part.strip() for part in code.split(";") if part.strip())


def statement(name: str, queries_dir: Path = QUERIES_DIR) -> str:
    """The one statement of ``queries/<name>.cypher``."""
    found = statements(name, queries_dir)
    if len(found) != 1:
        raise ValueError(f"queries/{name}.cypher holds {len(found)} statements, expected 1")
    return found[0]
