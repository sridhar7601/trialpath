"""Parse the eligibility criteria of every fetched trial into ``data/criteria/*.jsonl``.

One line per trial, spread over 100 files by the last two digits of the NCT number so that
no file is large. The files are committed: nobody needs a key, or this step, to run the
project.

Run it with ``make parse`` or ``python -m pipeline.parse_criteria``.
"""

from __future__ import annotations

import json
import logging
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator

import typer

from pipeline.config import Settings, get_settings
from pipeline.criteria_rules import TrialCriteria, parse_trial
from pipeline.fetch_mesh import (
    Descriptor,
    load_all_descriptors,
    load_mesh_tree,
    parent_tree_number,
)
from pipeline.fetch_trials import condition_mesh_ids, load_manifest, nct_id, snapshot_studies
from pipeline.jsonio import CamelModel
from pipeline.lexicon import Lexicon
from pipeline.logs import configure_logging

logger = logging.getLogger(__name__)


class MissingDataError(RuntimeError):
    """The fetched trials or the MeSH descriptors are not on disk."""


class ParseStats(CamelModel):
    """What the parser produced, for the console and the quality report."""

    trials: int
    trials_with_criteria: int
    criteria: int
    linked: int
    numeric: int
    by_category: dict[str, int]
    by_kind: dict[str, int]


def ancestors(mesh_ids: Iterable[str], descriptors: Iterable[Descriptor]) -> set[str]:
    """The given MeSH IDs and every broader descriptor."""
    by_id = {item.mesh_id: item for item in descriptors}
    owners = {number: item.mesh_id for item in by_id.values() for number in item.tree_numbers}
    found: set[str] = set()
    todo = [mesh_id for mesh_id in mesh_ids if mesh_id in by_id]
    while todo:
        mesh_id = todo.pop()
        if mesh_id in found:
            continue
        found.add(mesh_id)
        for number in by_id[mesh_id].tree_numbers:
            parent = parent_tree_number(number)
            if parent and parent in owners:
                todo.append(owners[parent])
    return found


def load_lexicon(settings: Settings) -> tuple[Lexicon, list[Descriptor]]:
    """The vocabulary: every MeSH disease when ``make data`` has run, else the committed tree."""
    descriptors = load_all_descriptors(settings)
    if descriptors is None:
        tree = load_mesh_tree(settings)
        if tree is None:
            raise MissingDataError("No MeSH data found. Run `make data` first.")
        descriptors = list(tree.descriptors)
    return Lexicon.from_files(descriptors, settings.data_dir), descriptors


def write_criteria(settings: Settings, parsed: Iterable[TrialCriteria]) -> None:
    """Write one line per trial, in NCT order, into the 100 bucket files."""
    buckets: dict[str, list[str]] = defaultdict(list)
    for trial in sorted(parsed, key=lambda item: item.nct):
        line = json.dumps(trial.to_json(), ensure_ascii=False, sort_keys=True)
        buckets[trial.nct[-2:]].append(line)
    settings.criteria_dir.mkdir(parents=True, exist_ok=True)
    for old in settings.criteria_dir.glob("*.jsonl"):
        old.unlink()
    for bucket in sorted(buckets):
        text = "\n".join(buckets[bucket]) + "\n"
        (settings.criteria_dir / f"{bucket}.jsonl").write_text(text, encoding="utf-8")


def read_criteria(settings: Settings) -> Iterator[TrialCriteria]:
    """Every parsed trial in ``data/criteria/``, in file order."""
    for path in sorted(settings.criteria_dir.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            yield TrialCriteria.model_validate(json.loads(line))


def stats(parsed: Iterable[TrialCriteria]) -> ParseStats:
    trials = with_criteria = 0
    categories: Counter[str] = Counter()
    kinds: Counter[str] = Counter()
    linked = numeric = 0
    for trial in parsed:
        trials += 1
        with_criteria += bool(trial.criteria)
        for criterion in trial.criteria:
            categories[criterion.category] += 1
            kinds[criterion.kind] += 1
            linked += bool(criterion.concepts)
            numeric += criterion.measure is not None
    return ParseStats(
        trials=trials,
        trials_with_criteria=with_criteria,
        criteria=sum(categories.values()),
        linked=linked,
        numeric=numeric,
        by_category=dict(sorted(categories.items())),
        by_kind=dict(sorted(kinds.items())),
    )


def parse_all(settings: Settings) -> ParseStats:
    """Parse every trial of the snapshot and write ``data/criteria/``."""
    manifest = load_manifest(settings)
    if manifest is None:
        raise MissingDataError("No trial snapshot found. Run `make data` first.")
    lexicon, descriptors = load_lexicon(settings)
    parsed = []
    for study in snapshot_studies(settings, manifest):
        text = study["protocolSection"].get("eligibilityModule", {}).get("eligibilityCriteria", "")
        own = ancestors(condition_mesh_ids(study), descriptors)
        parsed.append(parse_trial(nct_id(study), text, lexicon, own))
    write_criteria(settings, parsed)
    return stats(parsed)


def _report(result: ParseStats) -> None:
    share = result.trials_with_criteria / max(result.trials, 1)
    logger.info(
        "Parsed %d of %d trials (%.1f%%)", result.trials_with_criteria, result.trials, 100 * share
    )
    logger.info("  %-28s %7d", "criteria", result.criteria)
    logger.info("  %-28s %7d", "linked to a concept", result.linked)
    logger.info("  %-28s %7d", "with a number threshold", result.numeric)
    for name, count in {**result.by_kind, **result.by_category}.items():
        logger.info("  %-28s %7d", name, count)


app = typer.Typer(add_completion=False)


@app.command()
def main() -> None:
    """Parse eligibility criteria into data/criteria/ with the rule-based parser (no key)."""
    configure_logging()
    settings = get_settings()
    try:
        result = parse_all(settings)
    except MissingDataError as error:
        logger.error("%s", error)
        raise typer.Exit(code=1) from error
    _report(result)


if __name__ == "__main__":
    app()
