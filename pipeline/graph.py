"""Load the seed into a Relate store and read back what is in it."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import relate

from pipeline.embed import dequantize
from pipeline.jsonio import CamelModel
from pipeline.queries import QUERIES_DIR, statement, statements
from pipeline.seed import Row, read_chunk, read_detail, read_manifest

logger = logging.getLogger(__name__)

# Rows per write statement. CLAUDE.md asks for 1-5k.
BATCH_ROWS = 2000


class TopCondition(CamelModel):
    condition: str
    mesh_id: str
    trials: int


class GraphStats(CamelModel):
    """Node and relationship counts, and the conditions with the most trials."""

    nodes: dict[str, int]
    relationships: dict[str, int]
    top_conditions: tuple[TopCondition, ...]


def apply_schema(conn: relate.Connection, queries_dir: Path = QUERIES_DIR) -> None:
    for ddl in statements("schema", queries_dir):
        conn.execute(ddl).consume()


def _prepare(query: str, rows: list[Row], scale: float) -> list[Row]:
    """Turn the stored 8-bit trial vectors back into numbers the vector index takes."""
    if query != "load_trials":
        return rows
    return [{**row, "embedding": dequantize(row["embedding"], scale)} for row in rows]


def load_seed(conn: relate.Connection, seed_dir: Path, queries_dir: Path = QUERIES_DIR) -> None:
    """Apply the schema, then run every chunk through its load query, in manifest order.

    Every load query uses MERGE, so loading the same seed twice leaves the graph unchanged.
    """
    manifest = read_manifest(seed_dir)
    apply_schema(conn, queries_dir)
    for file in manifest.files:
        cypher = statement(file.query, queries_dir)
        rows = _prepare(file.query, read_chunk(seed_dir, file), manifest.embedding.scale)
        for start in range(0, len(rows), BATCH_ROWS):
            conn.execute(cypher, {"rows": rows[start : start + BATCH_ROWS]}).consume()
        logger.info("  %-22s %7d rows", file.query, len(rows))

    # Then every trial's own rows: sites, sponsor, interventions and criteria.
    details: dict[str, dict[str, Row]] = {query: {} for query in manifest.detail_queries}
    for nct in manifest.trials:
        for query, rows in read_detail(seed_dir, nct).items():
            for row in rows:
                # A site shared by several trials is written once.
                key = row["id"] if query == "load_sites" else f"{nct}:{len(details[query])}"
                details[query][key] = row
    for query in manifest.detail_queries:
        cypher = statement(query, queries_dir)
        rows = list(details[query].values())
        for start in range(0, len(rows), BATCH_ROWS):
            conn.execute(cypher, {"rows": rows[start : start + BATCH_ROWS]}).consume()
        logger.info("  %-22s %7d rows", query, len(rows))


def graph_stats(
    conn: relate.Connection, queries_dir: Path = QUERIES_DIR, limit: int = 10
) -> GraphStats:
    by_label, by_type, top = statements("stats", queries_dir)
    nodes: dict[str, Any] = {r["label"]: r["nodes"] for r in conn.execute(by_label)}
    rels: dict[str, Any] = {r["type"]: r["relationships"] for r in conn.execute(by_type)}
    conditions = [
        TopCondition(condition=r["condition"], mesh_id=r["meshId"], trials=r["trials"])
        for r in conn.execute(top, {"limit": limit})
    ]
    return GraphStats(nodes=nodes, relationships=rels, top_conditions=tuple(conditions))


def build_store(path: Path, seed_dir: Path, queries_dir: Path = QUERIES_DIR) -> GraphStats:
    """Build the single-file store at ``path`` from the seed.

    The store is built under a temporary name and moved into place at the end, so an
    interrupted build never leaves a half-loaded graph, and a rebuild starts clean.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.stem}.part{path.suffix}")
    part.unlink(missing_ok=True)
    conn = relate.connect(str(part))
    try:
        load_seed(conn, seed_dir, queries_dir)
        stats = graph_stats(conn, queries_dir)
        conn.flush()
    finally:
        conn.close()
    part.replace(path)
    return stats
