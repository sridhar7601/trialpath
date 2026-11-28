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

from pipeline.embed import DIMENSIONS, Embedder, embed_cached, quantize
from pipeline.fetch_mesh import Descriptor, MeshTree, broader_edges
from pipeline.fetch_trials import Study, condition_mesh_ids, nct_id
from pipeline.jsonio import CamelModel, read_json, write_json

# Chunks stay under 5 MB so the browser can fetch and parse them one by one.
MAX_CHUNK_BYTES = 4_500_000
MANIFEST = "manifest.json"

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


def trial_sections(
    studies: Iterable[Study],
    tree: MeshTree,
    embedder: Embedder,
    cache_dir: Path | None,
) -> tuple[list[Section], float]:
    """The sections for conditions, trials and everything attached to a trial.

    Returns the sections and the scale that turns the stored 8-bit vectors back.
    """
    conditions = condition_descriptors(tree)
    condition_ids = {item.mesh_id for item in conditions}
    ordered = sorted(studies, key=nct_id)

    trials: list[Row] = []
    studied: list[Row] = []
    interventions: list[Row] = []
    sites: dict[str, Row] = {}
    at_site: dict[tuple[str, str], Row] = {}
    sponsors: list[Row] = []
    for study in ordered:
        protocol = study["protocolSection"]
        nct = nct_id(study)
        trials.append(_trial_row(study))
        for mesh_id in dict.fromkeys(condition_mesh_ids(study)):
            if mesh_id in condition_ids:
                studied.append({"nct": nct, "meshId": mesh_id})
        seen: set[str] = set()
        for item in protocol.get("armsInterventionsModule", {}).get("interventions", []):
            name, kind = item.get("name", "").strip(), item.get("type", "OTHER")
            key = intervention_id(kind, name)
            if name and key not in seen:
                seen.add(key)
                interventions.append({"nct": nct, "id": key, "name": name, "type": kind})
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
            at_site[(nct, key)] = {"nct": nct, "siteId": key, "status": place.get("status")}
        sponsor = protocol.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {})
        if sponsor.get("name"):
            sponsors.append({"nct": nct, "name": sponsor["name"], "class": sponsor.get("class")})

    vectors, scale = quantize(
        embed_cached([trial_text(study) for study in ordered], embedder, cache_dir)
    )
    for row, vector in zip(trials, vectors, strict=True):
        row["embedding"] = vector.tolist()

    sections = [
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
        Section("load_trials", trials),
        Section("load_studies", studied),
        Section("load_interventions", interventions),
        Section("load_sites", [sites[key] for key in sorted(sites)]),
        Section("load_at_site", [at_site[key] for key in sorted(at_site)]),
        Section("load_sponsors", sponsors),
    ]
    return sections, scale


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
    seed_dir: Path,
    sections: Sequence[Section],
    *,
    embedder_name: str,
    scale: float,
    source: dict[str, Any],
) -> SeedManifest:
    """Write the chunks and the manifest. The same sections always give the same files."""
    seed_dir.mkdir(parents=True, exist_ok=True)
    for old in seed_dir.glob("*.json"):
        old.unlink()

    files: list[SeedFile] = []
    digest = hashlib.sha256()
    for section in sections:
        label = section.query.removeprefix("load_")
        for index, rows in enumerate(_chunks(section.rows)):
            name = f"{len(files):03d}-{label}-{index}.json"
            text = _dumps({"query": section.query, "rows": rows})
            (seed_dir / name).write_text(text, encoding="utf-8")
            digest.update(text.encode())
            files.append(SeedFile(name=name, query=section.query, rows=len(rows)))

    manifest = SeedManifest(
        version=digest.hexdigest()[:12],
        embedding=SeedEmbedding(model=embedder_name, dimensions=DIMENSIONS, scale=scale),
        source=source,
        counts={section.query: len(section.rows) for section in sections},
        files=tuple(files),
    )
    write_json(seed_dir / MANIFEST, manifest.to_json())
    return manifest


def read_manifest(seed_dir: Path) -> SeedManifest:
    return SeedManifest.model_validate(read_json(seed_dir / MANIFEST))


def read_chunk(seed_dir: Path, file: SeedFile) -> list[Row]:
    rows: list[Row] = read_json(seed_dir / file.name)["rows"]
    return rows
