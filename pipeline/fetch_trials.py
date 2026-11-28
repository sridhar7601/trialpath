"""Fetch the focus set of recruiting trials from ClinicalTrials.gov (API v2).

One JSON file per study goes to ``data/raw/trials/``, and ``data/raw/trials_manifest.json``
records what was asked for, when, and which studies came back. The manifest's list of
studies is the snapshot: later steps read that list, not whatever is in the folder.

Run it with ``make data`` or ``python -m pipeline.fetch_trials [--refresh]``.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Annotated, Any

import httpx
import typer
from pydantic import ValidationError

from pipeline.config import Settings, get_settings
from pipeline.http import PoliteClient
from pipeline.jsonio import CamelModel, read_json, write_json
from pipeline.logs import configure_logging

logger = logging.getLogger(__name__)

STUDIES_URL = "https://clinicaltrials.gov/api/v2/studies"
VERSION_URL = "https://clinicaltrials.gov/api/v2/version"

PAGE_SIZE = 1000
OVERALL_STATUS = "RECRUITING"
# An Essie expression. Checked against the live API (2.0.5): it gives the same studies in
# `filter.advanced` and in `query.term`; as a filter it does not change the ranking.
ADVANCED_FILTER = "AREA[StudyType]INTERVENTIONAL"

# Only what the graph needs: trial text, hard filters, criteria, interventions, sites,
# sponsor, and the MeSH terms ClinicalTrials.gov derives for conditions and interventions.
FIELDS: tuple[str, ...] = (
    "NCTId",
    "BriefTitle",
    "OfficialTitle",
    "BriefSummary",
    "OverallStatus",
    "StudyType",
    "Phase",
    "LastUpdatePostDate",
    "Condition",
    "Keyword",
    "EligibilityCriteria",
    "HealthyVolunteers",
    "Sex",
    "MinimumAge",
    "MaximumAge",
    "StdAge",
    "InterventionType",
    "InterventionName",
    "LeadSponsorName",
    "LeadSponsorClass",
    "LocationFacility",
    "LocationCity",
    "LocationState",
    "LocationCountry",
    "LocationStatus",
    "LocationGeoPoint",
    "ConditionMeshId",
    "ConditionMeshTerm",
    "InterventionMeshId",
    "InterventionMeshTerm",
)

Study = dict[str, Any]

_NCT_ID = re.compile(r"NCT\d{8}")


class SnapshotQuery(CamelModel):
    """Everything that decides which studies, and which parts of them, are fetched."""

    conditions: tuple[str, ...]
    overall_status: str
    advanced_filter: str
    api_fields: tuple[str, ...]


class TrialsManifest(CamelModel):
    """``data/raw/trials_manifest.json``."""

    fetched_at: str
    source: str
    api_version: str | None
    data_timestamp: str | None
    query: SnapshotQuery
    count: int
    count_by_condition: dict[str, int]
    nct_ids: tuple[str, ...]


class FetchResult(CamelModel):
    """What one run did."""

    manifest: TrialsManifest
    written: int
    kept: int
    up_to_date: bool


def snapshot_query(settings: Settings) -> SnapshotQuery:
    return SnapshotQuery(
        conditions=settings.focus_conditions,
        overall_status=OVERALL_STATUS,
        advanced_filter=ADVANCED_FILTER,
        api_fields=FIELDS,
    )


def build_params(condition: str, page_token: str | None = None) -> dict[str, str | int]:
    """Query parameters for one page of one condition."""
    params: dict[str, str | int] = {
        "query.cond": condition,
        "filter.overallStatus": OVERALL_STATUS,
        "filter.advanced": ADVANCED_FILTER,
        "fields": ",".join(FIELDS),
        "pageSize": PAGE_SIZE,
    }
    if page_token is None:
        # The total is only needed once, to check that paging returned every study.
        params["countTotal"] = "true"
    else:
        params["pageToken"] = page_token
    return params


def nct_id(study: Study) -> str:
    """The study's NCT number. Raises ``ValueError`` if it is missing or malformed."""
    value = study.get("protocolSection", {}).get("identificationModule", {}).get("nctId")
    if not isinstance(value, str) or not _NCT_ID.fullmatch(value):
        raise ValueError(f"Study without a valid NCT number: {value!r}")
    return value


def _browse_mesh_ids(study: Study, module: str) -> list[str]:
    meshes = study.get("derivedSection", {}).get(module, {}).get("meshes", [])
    return [mesh["id"] for mesh in meshes if isinstance(mesh.get("id"), str)]


def condition_mesh_ids(study: Study) -> list[str]:
    """MeSH descriptor IDs ClinicalTrials.gov derived from the study's conditions."""
    return _browse_mesh_ids(study, "conditionBrowseModule")


def intervention_mesh_ids(study: Study) -> list[str]:
    """MeSH descriptor IDs ClinicalTrials.gov derived from the study's interventions."""
    return _browse_mesh_ids(study, "interventionBrowseModule")


def iter_studies(client: PoliteClient, condition: str) -> Iterator[Study]:
    """Every matching study for one condition, following ``nextPageToken`` to the end."""
    page_token: str | None = None
    total: int | None = None
    seen = 0
    while True:
        payload = client.get(STUDIES_URL, build_params(condition, page_token)).json()
        if page_token is None:
            total = payload.get("totalCount")
        studies = payload.get("studies", [])
        seen += len(studies)
        logger.info("%s: %d of %s studies", condition, seen, total if total is not None else "?")
        yield from studies
        page_token = payload.get("nextPageToken")
        if not page_token:
            break
    if total is not None and seen != total:
        logger.warning("%s: the API reported %d studies but returned %d", condition, total, seen)


def load_manifest(settings: Settings) -> TrialsManifest | None:
    """The manifest of the last complete fetch, or ``None`` if there is none to trust."""
    path = settings.trials_manifest_path
    if not path.exists():
        return None
    try:
        return TrialsManifest.model_validate(read_json(path))
    except (ValueError, ValidationError):
        logger.warning("Ignoring %s: it is not a valid manifest", path)
        return None


def snapshot_studies(settings: Settings, manifest: TrialsManifest) -> Iterator[Study]:
    """The studies of the snapshot, read from disk in NCT-number order."""
    for study_id in manifest.nct_ids:
        study: Study = read_json(settings.trials_dir / f"{study_id}.json")
        yield study


def _is_complete(settings: Settings, manifest: TrialsManifest) -> bool:
    return all((settings.trials_dir / f"{study_id}.json").exists() for study_id in manifest.nct_ids)


def fetch_trials(
    settings: Settings,
    *,
    refresh: bool = False,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> FetchResult:
    """Bring ``data/raw/trials/`` and the manifest up to date.

    Does nothing when the last fetch asked for the same thing and its files are all still
    there. Otherwise it pages through the API and writes the studies that are not on disk
    yet; with ``refresh`` it downloads and overwrites every study.
    """
    query = snapshot_query(settings)
    previous = load_manifest(settings)
    if (
        not refresh
        and previous is not None
        and previous.query == query
        and _is_complete(settings, previous)
    ):
        return FetchResult(manifest=previous, written=0, kept=previous.count, up_to_date=True)

    written = 0
    kept = 0
    handled: set[str] = set()
    count_by_condition: dict[str, int] = {}

    with PoliteClient(settings, transport=transport, sleep=sleep) as client:
        version = client.get(VERSION_URL).json()
        for condition in query.conditions:
            count = 0
            for study in iter_studies(client, condition):
                study_id = nct_id(study)
                count += 1
                if study_id in handled:
                    # Already seen under another condition (for example lung and breast).
                    continue
                handled.add(study_id)
                path = settings.trials_dir / f"{study_id}.json"
                if path.exists() and not refresh:
                    kept += 1
                else:
                    write_json(path, study)
                    written += 1
            count_by_condition[condition] = count

    manifest = TrialsManifest(
        fetched_at=now().isoformat(timespec="seconds"),
        source=STUDIES_URL,
        api_version=version.get("apiVersion"),
        data_timestamp=version.get("dataTimestamp"),
        query=query,
        count=len(handled),
        count_by_condition=count_by_condition,
        nct_ids=tuple(sorted(handled)),
    )
    write_json(settings.trials_manifest_path, manifest.to_json())
    return FetchResult(manifest=manifest, written=written, kept=kept, up_to_date=False)


def _report(result: FetchResult, settings: Settings) -> None:
    manifest = result.manifest
    if result.up_to_date:
        logger.info("Trials are up to date (use --refresh to download them again).")
    else:
        logger.info("Wrote %d studies, kept %d already on disk.", result.written, result.kept)
    for condition, count in manifest.count_by_condition.items():
        logger.info("  %-28s %5d", condition, count)
    logger.info("  %-28s %5d", "total (each study once)", manifest.count)
    logger.info(
        "Snapshot fetched %s; ClinicalTrials.gov data of %s.",
        manifest.fetched_at,
        manifest.data_timestamp or "unknown date",
    )
    on_disk = sum(1 for _ in settings.trials_dir.glob("NCT*.json"))
    if on_disk > manifest.count:
        logger.info(
            "%d older files in %s are not part of this snapshot and are ignored.",
            on_disk - manifest.count,
            settings.trials_dir,
        )


app = typer.Typer(add_completion=False)


@app.command()
def main(
    refresh: Annotated[
        bool, typer.Option("--refresh", help="Download every study again and overwrite.")
    ] = False,
) -> None:
    """Fetch the recruiting interventional trials of the focus set from ClinicalTrials.gov."""
    configure_logging()
    settings = get_settings()
    try:
        result = fetch_trials(settings, refresh=refresh)
    except httpx.HTTPError as error:
        logger.error("ClinicalTrials.gov download failed: %s", error)
        raise typer.Exit(code=1) from error
    _report(result, settings)


if __name__ == "__main__":
    app()
