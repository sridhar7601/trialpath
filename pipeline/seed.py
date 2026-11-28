"""The graph as rows: turn fetched trials and the MeSH tree into the seed.

The seed is a folder of JSON chunks, each naming the load query its rows belong to. It is
the one hand-over between the data pipeline and every place the graph runs: Python builds
``trialpath.rl`` from it, and the browser loads the very same chunks into Relate WASM.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pipeline.criteria_rules import TrialCriteria
from pipeline.embed import DIMENSIONS, Embedder, embed_cached, quantize
from pipeline.fetch_mesh import Descriptor, MeshTree, broader_edges
from pipeline.fetch_trials import Study, condition_mesh_ids, nct_id
from pipeline.jsonio import CamelModel, read_json
from pipeline.lexicon import Lexicon

# Chunks stay under 5 MB so the browser can fetch and parse them one by one.
MAX_CHUNK_BYTES = 4_500_000
MANIFEST = "manifest.json"
TRIALS_DIR = "trials"

Row = dict[str, Any]

_AGE = re.compile(r"(\d+(?:\.\d+)?)\s*(year|month|week|day|hour|minute)", re.IGNORECASE)
_YEARS_PER = {
    "year": 1.0,
    "month": 1 / 12,
    "week": 1 / 52.18,
    "day": 1 / 365.25,
    "hour": 1 / 8766,
    "minute": 1 / 525960,
}


@dataclass(frozen=True)
class Section:
    """The rows for one load query, in the order they must be loaded."""

    query: str
    rows: list[Row]


class SeedFile(CamelModel):
    name: str
    query: str
    rows: int


class SeedEmbedding(CamelModel):
    model: str
    dimensions: int
    scale: float


class SeedManifest(CamelModel):
    """``manifest.json``: which chunks to load, in order, and how to read the vectors."""

    version: str
    embedding: SeedEmbedding
    source: dict[str, Any]
    counts: dict[str, int]
    files: tuple[SeedFile, ...]
    # One file per trial under trials/, each holding these sections in this order.
    trials: tuple[str, ...] = ()
    detail_queries: tuple[str, ...] = ()


def parse_age_years(text: str | None) -> float | None:
    """``"18 Years"`` gives 18.0, ``"6 Months"`` gives 0.5, no limit gives ``None``."""
    match = _AGE.search(text or "")
    if not match:
        return None
    return round(float(match.group(1)) * _YEARS_PER[match.group(2).lower()], 2)


def site_id(facility: str, city: str, state: str, country: str) -> str:
    """A stable ID for a site: the same facility in the same place is the same node."""
    key = "|".join(part.strip().lower() for part in (facility, city, state, country))
    return hashlib.sha1(key.encode()).hexdigest()[:12]


def intervention_id(kind: str, name: str) -> str:
    return f"{kind}:{' '.join(name.lower().split())}"


def trial_text(study: Study) -> str:
    """What a trial is found by: its title, brief summary and conditions."""
    protocol = study["protocolSection"]
    parts = [
        protocol["identificationModule"].get("briefTitle", ""),
        protocol.get("descriptionModule", {}).get("briefSummary", ""),
        "; ".join(protocol.get("conditionsModule", {}).get("conditions", [])),
    ]
    return "\n".join(part.strip() for part in parts if part.strip())


def _trial_row(study: Study) -> Row:
    protocol = study["protocolSection"]
    eligibility = protocol.get("eligibilityModule", {})
    phases = protocol.get("designModule", {}).get("phases", [])
    return {
        "nct": nct_id(study),
        "title": protocol["identificationModule"].get("briefTitle", ""),
        "briefSummary": protocol.get("descriptionModule", {}).get("briefSummary", ""),
        "phase": "/".join(phases) if phases else None,
        "status": protocol.get("statusModule", {}).get("overallStatus"),
        "minAgeYears": parse_age_years(eligibility.get("minimumAge")),
        "maxAgeYears": parse_age_years(eligibility.get("maximumAge")),
        "sex": eligibility.get("sex", "ALL"),
        "healthyVolunteers": bool(eligibility.get("healthyVolunteers", False)),
        "conditions": protocol.get("conditionsModule", {}).get("conditions", []),
        "criteriaCount": 0,
    }


def condition_descriptors(tree: MeshTree) -> list[Descriptor]:
    """The disease descriptors (branch C), keeping only their disease tree numbers."""
    conditions = []
    for item in tree.descriptors:
        numbers = tuple(n for n in item.tree_numbers if n.startswith("C"))
        if numbers:
            conditions.append(item.model_copy(update={"tree_numbers": numbers}))
    return conditions


@dataclass(frozen=True)
class SeedData:
    """Everything the seed holds, before it is written.

    ``core`` is loaded up front everywhere. ``details`` is one group of sections per trial
    (its sites, sponsor, interventions and criteria): Python loads all of them, the browser
    loads a trial's group when that trial becomes a candidate.
    """

    core: list[Section]
    details: dict[str, list[Section]]
    scale: float


# The order in which a trial's sections must be loaded.
DETAIL_QUERIES = (
    "load_interventions",
    "load_sites",
    "load_at_site",
    "load_sponsors",
    "load_criteria",
    "load_about",
)


def _concept_sections(lexicon: Lexicon, used: set[str], condition_ids: set[str]) -> list[Section]:
    """Concepts that criteria name or a patient can have, with their links."""
    keep = {concept_id for concept_id in used if concept_id in lexicon.concepts}
    keep |= {cid for cid, concept in lexicon.concepts.items() if concept.kind != "condition"}
    keep |= {cid for cid in lexicon.concepts if cid.startswith(("cond:", "mesh:D064726"))}
    todo = list(keep)
    while todo:  # pull in everything a kept concept points at
        concept = lexicon.concepts[todo.pop()]
        for other in (*concept.broader, *concept.contradicts):
            if other in lexicon.concepts and other not in keep:
                keep.add(other)
                todo.append(other)
    concepts = [lexicon.concepts[concept_id] for concept_id in sorted(keep)]
    return [
        Section("load_concepts", [{"id": c.id, "name": c.name, "kind": c.kind} for c in concepts]),
        Section(
            "load_concept_broader",
            [{"child": c.id, "parent": p} for c in concepts for p in c.broader if p in keep],
        ),
        Section(
            "load_same_as",
            [{"id": c.id, "meshId": c.same_as} for c in concepts if c.same_as in condition_ids],
        ),
        Section(
            "load_contradicts",
            [{"id": c.id, "other": o} for c in concepts for o in c.contradicts if o in keep],
        ),
    ]


def _criteria_sections(parsed: TrialCriteria | None) -> list[Section]:
    criteria = parsed.criteria if parsed else ()
    rows = [{"nct": parsed.nct if parsed else "", **item.to_json()} for item in criteria]
    for row in rows:
        del row["concepts"]
    about = [
        {"criterionId": item.id, "conceptId": concept_id}
        for item in criteria
        for concept_id in item.concepts
    ]
    return [Section("load_criteria", rows), Section("load_about", about)]


def build_seed_data(
    studies: Iterable[Study],
    tree: MeshTree,
    embedder: Embedder,
    cache_dir: Path | None,
    lexicon: Lexicon,
    criteria: dict[str, TrialCriteria],
) -> SeedData:
    """Rows for the whole graph, from the fetched trials, the MeSH tree and the criteria."""
    conditions = condition_descriptors(tree)
    condition_ids = {item.mesh_id for item in conditions}
    ordered = sorted(studies, key=nct_id)

    trials: list[Row] = []
    studied: list[Row] = []
    details: dict[str, list[Section]] = {}
    used_concepts: set[str] = set()
    for study in ordered:
        protocol = study["protocolSection"]
        nct = nct_id(study)
        parsed = criteria.get(nct)
        row = _trial_row(study)
        row["criteriaCount"] = len(parsed.criteria) if parsed else 0
        trials.append(row)
        for mesh_id in dict.fromkeys(condition_mesh_ids(study)):
            if mesh_id in condition_ids:
                studied.append({"nct": nct, "meshId": mesh_id})

        interventions: dict[str, Row] = {}
        for item in protocol.get("armsInterventionsModule", {}).get("interventions", []):
            name, kind = item.get("name", "").strip(), item.get("type", "OTHER")
            key = intervention_id(kind, name)
            if name:
                interventions.setdefault(key, {"nct": nct, "id": key, "name": name, "type": kind})
        sites: dict[str, Row] = {}
        at_site: dict[str, Row] = {}
        for place in protocol.get("contactsLocationsModule", {}).get("locations", []):
            facility, city = place.get("facility", ""), place.get("city", "")
            state, country = place.get("state", ""), place.get("country", "")
            key = site_id(facility, city, state, country)
            point = place.get("geoPoint", {})
            sites.setdefault(
                key,
                {
                    "id": key,
                    "facility": facility,
                    "city": city,
                    "state": state,
                    "country": country,
                    "latitude": point.get("lat"),
                    "longitude": point.get("lon"),
                },
            )
            at_site[key] = {"nct": nct, "siteId": key, "status": place.get("status")}
        sponsor = protocol.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {})
        sponsors = (
            [{"nct": nct, "name": sponsor["name"], "class": sponsor.get("class")}]
            if sponsor.get("name")
            else []
        )
        if parsed:
            used_concepts.update(c for item in parsed.criteria for c in item.concepts)
        details[nct] = [
            Section("load_interventions", list(interventions.values())),
            Section("load_sites", [sites[key] for key in sorted(sites)]),
            Section("load_at_site", [at_site[key] for key in sorted(at_site)]),
            Section("load_sponsors", sponsors),
            *_criteria_sections(parsed),
        ]

    vectors, scale = quantize(
        embed_cached([trial_text(study) for study in ordered], embedder, cache_dir)
    )
    for row, vector in zip(trials, vectors, strict=True):
        row["embedding"] = vector.tolist()

    core = [
        Section(
            "load_conditions",
            [
                {"meshId": c.mesh_id, "name": c.name, "treeNumbers": list(c.tree_numbers)}
                for c in conditions
            ],
        ),
        Section(
            "load_broader",
            [{"child": child, "parent": parent} for child, parent in broader_edges(conditions)],
        ),
        *_concept_sections(lexicon, used_concepts, condition_ids),
        Section("load_trials", trials),
        Section("load_studies", studied),
    ]
    return SeedData(core=core, details=details, scale=scale)


def _dumps(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _chunks(rows: Sequence[Row]) -> list[list[Row]]:
    """Split rows so that each chunk's JSON stays under ``MAX_CHUNK_BYTES``."""
    chunks: list[list[Row]] = [[]]
    size = 0
    for row in rows:
        row_size = len(_dumps(row).encode()) + 1
        if chunks[-1] and size + row_size > MAX_CHUNK_BYTES:
            chunks.append([])
            size = 0
        chunks[-1].append(row)
        size += row_size
    return chunks


def write_seed(
    seed_dir: Path, data: SeedData, *, embedder_name: str, source: dict[str, Any]
) -> SeedManifest:
    """Write the chunks, the per-trial files and the manifest.

    The same data always gives the same files, so a rebuild that changes nothing leaves
    the folder (and git) untouched.
    """
    trials_dir = seed_dir / TRIALS_DIR
    trials_dir.mkdir(parents=True, exist_ok=True)
    stale = set(seed_dir.glob("*.json")) | set(trials_dir.glob("*.json"))

    def write(path: Path, text: str) -> None:
        stale.discard(path)
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            path.write_text(text, encoding="utf-8")

    files: list[SeedFile] = []
    digest = hashlib.sha256()
    counts: dict[str, int] = {}
    for section in data.core:
        counts[section.query] = len(section.rows)
        label = section.query.removeprefix("load_")
        for index, rows in enumerate(_chunks(section.rows)):
            name = f"{len(files):03d}-{label}-{index}.json"
            text = _dumps({"query": section.query, "rows": rows})
            write(seed_dir / name, text)
            digest.update(text.encode())
            files.append(SeedFile(name=name, query=section.query, rows=len(rows)))
    for nct in sorted(data.details):
        sections = data.details[nct]
        for section in sections:
            counts[section.query] = counts.get(section.query, 0) + len(section.rows)
        text = _dumps(
            {"nct": nct, "sections": [{"query": s.query, "rows": s.rows} for s in sections]}
        )
        write(trials_dir / f"{nct}.json", text)
        digest.update(text.encode())

    manifest = SeedManifest(
        version=digest.hexdigest()[:12],
        embedding=SeedEmbedding(model=embedder_name, dimensions=DIMENSIONS, scale=data.scale),
        source=source,
        counts=counts,
        files=tuple(files),
        trials=tuple(sorted(data.details)),
        detail_queries=DETAIL_QUERIES,
    )
    write(seed_dir / MANIFEST, json.dumps(manifest.to_json(), indent=2, sort_keys=True) + "\n")
    for path in stale:
        path.unlink()
    return manifest


def read_manifest(seed_dir: Path) -> SeedManifest:
    return SeedManifest.model_validate(read_json(seed_dir / MANIFEST))


def read_chunk(seed_dir: Path, file: SeedFile) -> list[Row]:
    rows: list[Row] = read_json(seed_dir / file.name)["rows"]
    return rows


def read_detail(seed_dir: Path, nct: str) -> dict[str, list[Row]]:
    """One trial's rows by load query."""
    sections = read_json(seed_dir / TRIALS_DIR / f"{nct}.json")["sections"]
    return {section["query"]: section["rows"] for section in sections}
