"""Seed and graph: 20 real trials into an in-memory store, counts, roll-up, idempotence."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
import relate

from pipeline.build_graph import MissingSeedError, build
from pipeline.config import Settings
from pipeline.fetch_mesh import MeshTree
from pipeline.fetch_trials import Study
from pipeline.graph import graph_stats, load_seed
from pipeline.seed import (
    MAX_CHUNK_BYTES,
    Section,
    SeedManifest,
    intervention_id,
    parse_age_years,
    read_manifest,
    site_id,
    trial_sections,
    trial_text,
    write_seed,
)
from tests.conftest import FakeEmbedder


@pytest.fixture
def seed_dir(
    studies20: list[Study], mesh_tree: MeshTree, embedder: FakeEmbedder, tmp_path: Path
) -> Path:
    sections, scale = trial_sections(studies20, mesh_tree, embedder, None)
    out = tmp_path / "seed"
    write_seed(out, sections, embedder_name=embedder.name, scale=scale, source={"test": True})
    return out


@pytest.fixture
def conn() -> Iterator[relate.Connection]:
    connection = relate.connect(":memory:")
    try:
        yield connection
    finally:
        connection.close()


@pytest.mark.parametrize(
    ("text", "years"),
    [("18 Years", 18.0), ("6 Months", 0.5), ("1 Year", 1.0), (None, None), ("N/A", None)],
)
def test_parse_age_years(text: str | None, years: float | None) -> None:
    assert parse_age_years(text) == years


def test_ids_are_stable_and_ignore_case_and_spacing() -> None:
    assert site_id("Mayo Clinic", "Rochester", "Minnesota", "United States") == site_id(
        " mayo clinic", "ROCHESTER", "minnesota", "United States "
    )
    assert site_id("A", "B", "", "C") != site_id("A", "X", "", "C")
    assert intervention_id("DRUG", "  Trastuzumab   Deruxtecan ") == "DRUG:trastuzumab deruxtecan"


def test_trial_text_joins_title_summary_and_conditions(studies20: list[Study]) -> None:
    study = studies20[0]
    text = trial_text(study)

    assert text.startswith(study["protocolSection"]["identificationModule"]["briefTitle"])
    assert study["protocolSection"]["conditionsModule"]["conditions"][0] in text


def test_seed_is_the_same_on_every_run(
    studies20: list[Study], mesh_tree: MeshTree, embedder: FakeEmbedder, tmp_path: Path
) -> None:
    manifests: list[SeedManifest] = []
    for name in ("a", "b"):
        sections, scale = trial_sections(reversed(studies20), mesh_tree, embedder, None)
        manifests.append(
            write_seed(tmp_path / name, sections, embedder_name="x", scale=scale, source={})
        )

    assert manifests[0] == manifests[1]
    for file in manifests[0].files:
        assert (tmp_path / "a" / file.name).read_bytes() == (
            tmp_path / "b" / file.name
        ).read_bytes()


def test_seed_chunks_stay_small_and_stale_chunks_are_removed(tmp_path: Path) -> None:
    rows = [{"id": i, "text": "x" * 1000} for i in range(6000)]  # about 6 MB of JSON
    (tmp_path / "999-stale-0.json").write_text("{}", encoding="utf-8")

    manifest = write_seed(
        tmp_path, [Section("load_things", rows)], embedder_name="x", scale=1.0, source={}
    )

    assert len(manifest.files) == 2
    assert sum(file.rows for file in manifest.files) == 6000
    assert not (tmp_path / "999-stale-0.json").exists()
    for file in manifest.files:
        assert (tmp_path / file.name).stat().st_size <= MAX_CHUNK_BYTES + 100
    assert read_manifest(tmp_path) == manifest


def test_graph_counts_match_the_fixture(
    conn: relate.Connection, seed_dir: Path, studies20: list[Study]
) -> None:
    load_seed(conn, seed_dir)
    stats = graph_stats(conn)

    locations = sum(
        len(s["protocolSection"]["contactsLocationsModule"]["locations"]) for s in studies20
    )
    assert stats.nodes["Trial"] == 20
    assert stats.nodes["Condition"] == 633
    assert stats.relationships["BROADER"] == 911
    assert stats.relationships["SPONSORED_BY"] == 20
    assert stats.relationships["AT_SITE"] == locations
    assert stats.nodes["Site"] <= locations
    assert stats.relationships["STUDIES"] >= 19  # one fixture trial has no MeSH condition


def test_broader_roll_up_counts_a_trial_for_every_ancestor(
    conn: relate.Connection, seed_dir: Path
) -> None:
    load_seed(conn, seed_dir)
    top = {item.condition: item.trials for item in graph_stats(conn, limit=200).top_conditions}

    # 7 breast, 7 lung and 5 colorectal trials; the twentieth has no MeSH condition.
    assert top["Neoplasms"] == 19
    # A trial can study more than one of the three, so these are lower bounds.
    assert top["Breast Neoplasms"] >= 7
    assert top["Carcinoma, Non-Small-Cell Lung"] >= 7
    assert top["Colorectal Neoplasms"] >= 5
    assert top["Lung Neoplasms"] >= 7  # reached only through BROADER
    assert top["Breast Diseases"] >= 7


def test_loading_the_seed_twice_changes_nothing(conn: relate.Connection, seed_dir: Path) -> None:
    load_seed(conn, seed_dir)
    first = graph_stats(conn)

    load_seed(conn, seed_dir)

    assert graph_stats(conn) == first


def test_trial_properties_and_site_location(conn: relate.Connection, seed_dir: Path) -> None:
    load_seed(conn, seed_dir)

    trial = conn.execute(
        "MATCH (t:Trial) WHERE t.minAgeYears IS NOT NULL "
        "RETURN t.status AS status, t.sex AS sex, t.minAgeYears AS minAge, "
        "size(t.conditions) AS conditions ORDER BY t.nct LIMIT 1"
    ).single()
    assert trial["status"] == "RECRUITING"
    assert trial["sex"] in {"ALL", "MALE", "FEMALE"}
    assert trial["minAge"] >= 0
    assert trial["conditions"] >= 1

    site = conn.execute(
        "MATCH (:Trial)-[a:AT_SITE]->(s:Site) WHERE s.location IS NOT NULL "
        "RETURN s.location.latitude AS lat, s.location.longitude AS lon, a.status AS status "
        "ORDER BY s.id LIMIT 1"
    ).single()
    assert -90 <= site["lat"] <= 90
    assert -180 <= site["lon"] <= 180


def test_vector_and_full_text_search_find_trials(
    conn: relate.Connection, seed_dir: Path, studies20: list[Study], embedder: FakeEmbedder
) -> None:
    load_seed(conn, seed_dir)
    target = studies20[3]
    nct = target["protocolSection"]["identificationModule"]["nctId"]

    by_vector = conn.execute(
        "MATCH (t:Trial) SEARCH t IN (VECTOR INDEX trial_embedding FOR $v LIMIT 1) "
        "SCORE AS score RETURN t.nct AS nct, score",
        {"v": embedder.encode([trial_text(target)])[0].tolist()},
    ).single()
    assert by_vector["nct"] == nct
    assert by_vector["score"] > 0.99  # the 8-bit export barely moves the vector

    by_text = [
        row["nct"]
        for row in conn.execute(
            "MATCH (t:Trial) SEARCH t IN (FULLTEXT INDEX trial_text FOR $q LIMIT 20) "
            "SCORE AS score RETURN t.nct AS nct ORDER BY score DESC",
            {"q": "breast"},
        )
    ]
    assert len(by_text) >= 5


def test_build_uses_the_committed_seed_when_there_is_no_fetched_data(
    settings: Settings, seed_dir: Path
) -> None:
    # The settings fixture has no fetched data; give it the fixture seed as its web seed.
    target = settings.model_copy(update={"web_dir": seed_dir.parent / "web"})
    target.seed_dir.parent.mkdir(parents=True)
    seed_dir.rename(target.seed_dir)

    stats = build(target)

    assert stats.nodes["Trial"] == 20
    assert target.graph_path.exists()
    assert not list(target.graph_path.parent.glob("*.part*"))
    assert json.loads((target.seed_dir / "manifest.json").read_text())["source"] == {"test": True}


def test_build_without_seed_or_data_says_what_to_run(settings: Settings, tmp_path: Path) -> None:
    empty = settings.model_copy(update={"web_dir": tmp_path / "web"})

    with pytest.raises(MissingSeedError, match="make data"):
        build(empty)
