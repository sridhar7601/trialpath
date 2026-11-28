"""Build ``data/mesh_tree.json``: the MeSH terms the fetched trials use, with their ancestors.

Downloads the NLM MeSH descriptor file for one year, reads it as a stream, and keeps the
descriptors of the C (Diseases) and D (Chemicals and Drugs) branches that a trial in the
snapshot names as a condition or an intervention, plus every ancestor of those. The
hierarchy comes from the tree numbers: the parent of ``C04.588.180`` is ``C04.588``.

Run it after ``fetch_trials`` with ``make data`` or ``python -m pipeline.fetch_mesh``.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
import time
from collections.abc import Callable, Iterable, Iterator
from io import BufferedReader
from pathlib import Path
from typing import Annotated
from xml.etree import ElementTree

import httpx
import typer
from pydantic import ValidationError

from pipeline.config import Settings, get_settings
from pipeline.fetch_trials import (
    condition_mesh_ids,
    intervention_mesh_ids,
    load_manifest,
    snapshot_studies,
)
from pipeline.http import PoliteClient
from pipeline.jsonio import CamelModel, read_json, write_json
from pipeline.logs import configure_logging

logger = logging.getLogger(__name__)

# The official NLM download. The .gz is the same XML as descYEAR.xml at a twentieth of the size.
MESH_URL = "https://nlmpubs.nlm.nih.gov/projects/mesh/MESH_FILES/xmlmesh/desc{year}.gz"

# C = Diseases, D = Chemicals and Drugs.
KEPT_BRANCHES = ("C", "D")


class MissingTrialsError(RuntimeError):
    """There is no trial snapshot to take the MeSH terms from."""


class Descriptor(CamelModel):
    """One MeSH descriptor: its tree numbers in the kept branches, and its other names."""

    mesh_id: str
    name: str
    tree_numbers: tuple[str, ...]
    synonyms: tuple[str, ...] = ()


class MeshSource(CamelModel):
    """What ``mesh_tree.json`` was built from. A changed source means a rebuild."""

    mesh_year: int
    url: str
    sha256: str
    trials_fetched_at: str
    trial_count: int
    # MeSH terms named by the parsed eligibility criteria (0 before `make parse` has run).
    criteria_terms: int = 0
    criteria_sha256: str = ""


class MeshTree(CamelModel):
    """``data/mesh_tree.json``."""

    source: MeshSource
    descriptors: tuple[Descriptor, ...]


class MeshResult(CamelModel):
    """What one run did."""

    tree: MeshTree
    up_to_date: bool


def parent_tree_number(tree_number: str) -> str | None:
    """``C04.588.180`` gives ``C04.588``; a top-level number like ``C04`` has no parent."""
    parent, dot, _ = tree_number.rpartition(".")
    return parent if dot else None


def _open(path: Path) -> gzip.GzipFile | BufferedReader:
    return gzip.open(path, "rb") if path.suffix == ".gz" else path.open("rb")


def iter_descriptors(path: Path) -> Iterator[Descriptor]:
    """The C and D descriptors of a MeSH descriptor file (``.xml`` or ``.gz``).

    The file is over 300 MB of XML, so each record is dropped from memory once read.
    """
    with _open(path) as file:
        root: ElementTree.Element | None = None
        for event, element in ElementTree.iterparse(file, events=("start", "end")):
            if root is None:
                root = element
                continue
            if event != "end" or element.tag != "DescriptorRecord":
                continue
            # Direct children only: a record also mentions other descriptors further down.
            mesh_id = element.findtext("DescriptorUI")
            name = element.findtext("DescriptorName/String")
            tree_numbers = sorted(
                node.text
                for node in element.findall("TreeNumberList/TreeNumber")
                if node.text and node.text.startswith(KEPT_BRANCHES)
            )
            if mesh_id and name and tree_numbers:
                # Entry terms: "Breast Cancer" and "Mammary Carcinoma" for Breast Neoplasms.
                terms = {
                    node.text.strip()
                    for node in element.iterfind("ConceptList/Concept/TermList/Term/String")
                    if node.text
                }
                yield Descriptor(
                    mesh_id=mesh_id,
                    name=name,
                    tree_numbers=tuple(tree_numbers),
                    synonyms=tuple(sorted(terms - {name})),
                )
            root.clear()


def _owners(descriptors: Iterable[Descriptor]) -> dict[str, str]:
    """Tree number to the ID of the descriptor that sits at it."""
    return {number: item.mesh_id for item in descriptors for number in item.tree_numbers}


def broader_edges(descriptors: Iterable[Descriptor]) -> list[tuple[str, str]]:
    """``(child, parent)`` descriptor IDs, one pair per parent, sorted.

    A descriptor with several tree numbers can have several parents.
    """
    items = list(descriptors)
    owners = _owners(items)
    edges: set[tuple[str, str]] = set()
    for item in items:
        for number in item.tree_numbers:
            parent = parent_tree_number(number)
            parent_id = owners.get(parent) if parent else None
            if parent_id and parent_id != item.mesh_id:
                edges.add((item.mesh_id, parent_id))
    return sorted(edges)


def with_ancestors(seed_ids: Iterable[str], descriptors: Iterable[Descriptor]) -> list[Descriptor]:
    """The seed descriptors and all their ancestors, sorted by ID.

    Seeds that are not among ``descriptors`` are left out.
    """
    by_id = {item.mesh_id: item for item in descriptors}
    owners = _owners(by_id.values())
    kept: set[str] = set()
    todo = [mesh_id for mesh_id in seed_ids if mesh_id in by_id]
    while todo:
        mesh_id = todo.pop()
        if mesh_id in kept:
            continue
        kept.add(mesh_id)
        for number in by_id[mesh_id].tree_numbers:
            parent = parent_tree_number(number)
            parent_id = owners.get(parent) if parent else None
            if parent_id and parent_id not in kept:
                todo.append(parent_id)
    return [by_id[mesh_id] for mesh_id in sorted(kept)]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def all_descriptors_path(settings: Settings) -> Path:
    """Every C and D descriptor with its synonyms, as JSON: quick to read back. Git-ignored."""
    return settings.mesh_dir / f"descriptors{settings.mesh_year}.json"


def load_all_descriptors(settings: Settings) -> list[Descriptor] | None:
    """Every C and D descriptor, or ``None`` before ``make data`` has run."""
    path = all_descriptors_path(settings)
    if not path.exists():
        return None
    return [Descriptor.model_validate(item) for item in read_json(path)]


def criteria_mesh_ids(settings: Settings) -> set[str]:
    """MeSH IDs that the parsed eligibility criteria in ``data/criteria/`` refer to."""
    found: set[str] = set()
    for path in sorted(settings.criteria_dir.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            for criterion in json.loads(line).get("criteria", []):
                for concept in criterion.get("concepts", []):
                    if concept.startswith("mesh:"):
                        found.add(concept.removeprefix("mesh:"))
    return found


def load_mesh_tree(settings: Settings) -> MeshTree | None:
    """The committed tree, or ``None`` if it is missing or not readable."""
    path = settings.mesh_tree_path
    if not path.exists():
        return None
    try:
        return MeshTree.model_validate(read_json(path))
    except (ValueError, ValidationError):
        logger.warning("Ignoring %s: it is not a valid MeSH tree file", path)
        return None


def fetch_mesh(
    settings: Settings,
    *,
    refresh: bool = False,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> MeshResult:
    """Bring ``data/mesh_tree.json`` up to date with the trial snapshot.

    The descriptor file is downloaded once and kept. The tree is rebuilt only when the
    descriptor file or the trial snapshot has changed, or with ``refresh``.
    """
    manifest = load_manifest(settings)
    if manifest is None:
        raise MissingTrialsError("No trial snapshot found. Run `make data` (fetch_trials) first.")

    url = MESH_URL.format(year=settings.mesh_year)
    archive = settings.mesh_dir / f"desc{settings.mesh_year}.gz"
    if refresh or not archive.exists():
        logger.info("Downloading %s", url)
        with PoliteClient(settings, transport=transport, sleep=sleep) as client:
            client.download(url, archive)

    criteria_ids = criteria_mesh_ids(settings)
    source = MeshSource(
        mesh_year=settings.mesh_year,
        url=url,
        sha256=_sha256(archive),
        trials_fetched_at=manifest.fetched_at,
        trial_count=manifest.count,
        criteria_terms=len(criteria_ids),
        criteria_sha256=hashlib.sha256("\n".join(sorted(criteria_ids)).encode()).hexdigest(),
    )
    previous = load_mesh_tree(settings)
    if (
        not refresh
        and previous is not None
        and previous.source == source
        and all_descriptors_path(settings).exists()
    ):
        return MeshResult(tree=previous, up_to_date=True)

    condition_ids: set[str] = set()
    intervention_ids: set[str] = set()
    for study in snapshot_studies(settings, manifest):
        condition_ids.update(condition_mesh_ids(study))
        intervention_ids.update(intervention_mesh_ids(study))

    descriptors = list(iter_descriptors(archive))
    write_json(all_descriptors_path(settings), [item.to_json() for item in descriptors])
    known = {item.mesh_id for item in descriptors}
    logger.info("MeSH %d: %d descriptors in branches C and D", settings.mesh_year, len(descriptors))
    logger.info(
        "Trials name %d condition terms (%d not in C or D) and %d intervention terms "
        "(%d not in C or D: procedures, and newer drugs that are not descriptors yet)",
        len(condition_ids),
        len(condition_ids - known),
        len(intervention_ids),
        len(intervention_ids - known),
    )

    logger.info("Parsed eligibility criteria name %d terms", len(criteria_ids))
    kept = with_ancestors(condition_ids | intervention_ids | criteria_ids, descriptors)
    tree = MeshTree(source=source, descriptors=tuple(kept))
    write_json(settings.mesh_tree_path, tree.to_json())
    return MeshResult(tree=tree, up_to_date=False)


def _report(result: MeshResult, settings: Settings) -> None:
    descriptors = result.tree.descriptors
    if result.up_to_date:
        logger.info("MeSH tree is up to date (use --refresh to rebuild it).")
    else:
        logger.info("Wrote %s", settings.mesh_tree_path)
    for branch, label in (("C", "diseases"), ("D", "chemicals and drugs")):
        count = sum(
            1 for item in descriptors if any(n.startswith(branch) for n in item.tree_numbers)
        )
        logger.info("  %-28s %5d", f"{branch} ({label})", count)
    logger.info("  %-28s %5d", "descriptors kept", len(descriptors))
    logger.info("  %-28s %5d", "parent links", len(broader_edges(descriptors)))


app = typer.Typer(add_completion=False)


@app.command()
def main(
    refresh: Annotated[
        bool, typer.Option("--refresh", help="Download the MeSH file again and rebuild.")
    ] = False,
) -> None:
    """Build data/mesh_tree.json from the NLM MeSH descriptor file and the fetched trials."""
    configure_logging()
    settings = get_settings()
    try:
        result = fetch_mesh(settings, refresh=refresh)
    except MissingTrialsError as error:
        logger.error("%s", error)
        raise typer.Exit(code=1) from error
    except httpx.HTTPError as error:
        logger.error(
            "MeSH %d download failed: %s. Check that this year is published; "
            "MESH_YEAR chooses another one.",
            settings.mesh_year,
            error,
        )
        raise typer.Exit(code=1) from error
    _report(result, settings)


if __name__ == "__main__":
    app()
