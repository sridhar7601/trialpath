"""Build ``data/trialpath.rl``, and the seed it is built from.

With the fetched data on disk (after ``make data``) the seed in ``web/public/seed/`` is
written first. On a fresh clone there is no fetched data, and the committed seed is used
as it is: no network, no model, no key.

Run it with ``make graph`` or ``python -m pipeline.build_graph``.
"""

from __future__ import annotations

import logging
import time
from typing import Annotated

import typer

from pipeline.config import Settings, get_settings
from pipeline.embed import Embedder, MiniLMEmbedder
from pipeline.fetch_mesh import load_mesh_tree
from pipeline.fetch_trials import load_manifest, snapshot_studies
from pipeline.graph import GraphStats, build_store
from pipeline.logs import configure_logging
from pipeline.parse_criteria import load_lexicon, read_criteria
from pipeline.seed import MANIFEST, SeedManifest, build_seed_data, read_manifest, write_seed

logger = logging.getLogger(__name__)


class MissingSeedError(RuntimeError):
    """There is neither fetched data nor a seed to build the graph from."""


def export_seed(settings: Settings, embedder: Embedder | None = None) -> SeedManifest | None:
    """Write the seed from the fetched trials and the MeSH tree.

    Returns ``None`` when there is no fetched data, which is the normal case on a fresh clone.
    """
    manifest = load_manifest(settings)
    tree = load_mesh_tree(settings)
    if manifest is None or tree is None:
        return None
    embedder = embedder or MiniLMEmbedder()
    lexicon, _ = load_lexicon(settings)
    criteria = {trial.nct: trial for trial in read_criteria(settings)}
    if not criteria:
        logger.warning("No parsed criteria in %s: run `make parse`.", settings.criteria_dir)
    data = build_seed_data(
        snapshot_studies(settings, manifest),
        tree,
        embedder,
        settings.embedding_cache_dir,
        lexicon,
        criteria,
    )
    return write_seed(
        settings.seed_dir,
        data,
        embedder_name=embedder.name,
        source={
            "parser": next(iter(criteria.values())).parser if criteria else None,
            "trialsFetchedAt": manifest.fetched_at,
            "trialsDataTimestamp": manifest.data_timestamp,
            "trialCount": manifest.count,
            "meshYear": tree.source.mesh_year,
        },
    )


def build(
    settings: Settings, *, from_seed: bool = False, embedder: Embedder | None = None
) -> GraphStats:
    """Refresh the seed when there is fetched data, then build the store from the seed."""
    if not from_seed:
        written = export_seed(settings, embedder)
        if written is None:
            logger.info("No fetched data here: building from the committed seed.")
        else:
            logger.info("Seed %s: %d files", written.version, len(written.files))
    if not (settings.seed_dir / MANIFEST).exists():
        raise MissingSeedError(
            f"No seed in {settings.seed_dir} and no fetched data. Run `make data` first."
        )
    logger.info("Loading seed %s", read_manifest(settings.seed_dir).version)
    return build_store(settings.graph_path, settings.seed_dir, settings.queries_dir)


def _report(stats: GraphStats) -> None:
    logger.info("Nodes")
    for label, count in stats.nodes.items():
        logger.info("  %-22s %7d", label, count)
    logger.info("Relationships")
    for kind, count in stats.relationships.items():
        logger.info("  %-22s %7d", kind, count)
    logger.info("Conditions with the most trials (a trial counts for every broader term)")
    for item in stats.top_conditions:
        logger.info("  %-40s %5d", item.condition, item.trials)


app = typer.Typer(add_completion=False)


@app.command()
def main(
    from_seed: Annotated[
        bool,
        typer.Option("--from-seed", help="Use the seed as it is; do not rewrite it."),
    ] = False,
) -> None:
    """Build data/trialpath.rl (and the web seed) from the fetched trials and MeSH tree."""
    configure_logging()
    settings = get_settings()
    started = time.perf_counter()
    try:
        stats = build(settings, from_seed=from_seed)
    except MissingSeedError as error:
        logger.error("%s", error)
        raise typer.Exit(code=1) from error
    _report(stats)
    logger.info("Built %s in %.1f s", settings.graph_path, time.perf_counter() - started)


if __name__ == "__main__":
    app()
