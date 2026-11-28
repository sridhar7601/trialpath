"""Seed and graph: 20 real trials into an in-memory store, counts, roll-up, idempotence."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import relate

from pipeline.build_graph import MissingSeedError, build
from pipeline.config import Settings
from pipeline.criteria_rules import TrialCriteria
from pipeline.fetch_mesh import MeshTree
from pipeline.fetch_trials import Study
from pipeline.graph import graph_stats, load_seed
from pipeline.lexicon import Lexicon
from pipeline.seed import (
    MAX_CHUNK_BYTES,
    Section,
    SeedData,
    build_seed_data,
    intervention_id,
    parse_age_years,
    read_detail,
    read_manifest,
    site_id,
    trial_text,
    write_seed,
)
from tests.conftest import FakeEmbedder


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


def test_seed_has_a_core_and_one_file_per_trial(seed_dir: Path) -> None:
    manifest = read_manifest(seed_dir)

    assert len(manifest.trials) == 20
    assert [file.query for file in manifest.files][:2] == ["load_conditions", "load_broader"]
    assert manifest.counts["load_trials"] == 20
    detail = read_detail(seed_dir, manifest.trials[0])
    assert tuple(detail) == manifest.detail_queries
    assert detail["load_criteria"][0]["nct"] == manifest.trials[0]
    assert "concepts" not in detail["load_criteria"][0]  # they are the load_about rows


def test_seed_is_the_same_on_every_run(
    studies20: list[Study],
    mesh_tree: MeshTree,
    lexicon: Lexicon,
    criteria20: dict[str, TrialCriteria],
    embedder: FakeEmbedder,
    tmp_path: Path,
) -> None:
    manifests = []
    for name in ("a", "b"):
        data = build_seed_data(reversed(studies20), mesh_tree, embedder, None, lexicon, criteria20)
        manifests.append(write_seed(tmp_path / name, data, embedder_name="x", source={}))

    assert manifests[0] == manifests[1]
    names = [file.name for file in manifests[0].files]
    names += [f"trials/{nct}.json" for nct in manifests[0].trials]
    for name in names:
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()


def test_rewriting_an_unchanged_seed_touches_no_file(
    seed_dir: Path,
    studies20: list[Study],
    mesh_tree: MeshTree,
    lexicon: Lexicon,
    criteria20: dict[str, TrialCriteria],
    embedder: FakeEmbedder,
) -> None:
    before = {path: path.stat().st_mtime_ns for path in seed_dir.rglob("*.json")}
    (seed_dir / "trials" / "NCT99999999.json").write_text("{}", encoding="utf-8")

    data = build_seed_data(studies20, mesh_tree, embedder, None, lexicon, criteria20)
    write_seed(seed_dir, data, embedder_name=embedder.name, source={"test": True})

    # Nothing rewritten, and the file that no longer belongs is gone.
    assert {path: path.stat().st_mtime_ns for path in seed_dir.rglob("*.json")} == before


def test_seed_chunks_stay_small(tmp_path: Path) -> None:
    rows = [{"id": i, "text": "x" * 1000} for i in range(6000)]  # about 6 MB of JSON
    data = SeedData(core=[Section("load_things", rows)], details={}, scale=1.0)

    manifest = write_seed(tmp_path, data, embedder_name="x", source={})

    assert len(manifest.files) == 2
    assert sum(file.rows for file in manifest.files) == 6000
    for file in manifest.files:
        assert (tmp_path / file.name).stat().st_size <= MAX_CHUNK_BYTES + 100
    assert read_manifest(tmp_path) == manifest


def test_graph_counts_match_the_fixture(graph: relate.Connection, studies20: list[Study]) -> None:
    stats = graph_stats(graph)

    locations = sum(
        len(s["protocolSection"]["contactsLocationsModule"]["locations"]) for s in studies20
    )
    assert stats.nodes["Trial"] == 20
    assert stats.nodes["Condition"] >= 600
    assert stats.relationships["BROADER"] > stats.nodes["Condition"]
    assert stats.relationships["SPONSORED_BY"] == 20
    assert stats.relationships["AT_SITE"] == locations
    assert stats.nodes["Site"] <= locations
    assert stats.relationships["STUDIES"] >= 19  # one fixture trial has no MeSH condition


def test_criteria_and_concepts_are_in_the_graph(
    graph: relate.Connection, criteria20: dict[str, TrialCriteria]
) -> None:
    stats = graph_stats(graph)
    total = sum(len(trial.criteria) for trial in criteria20.values())

    assert stats.nodes["Criterion"] == stats.relationships["HAS_CRITERION"] == total
    assert stats.relationships["ABOUT"] >= 100
    assert stats.relationships["SAME_AS"] >= 10
    assert stats.relationships["CONTRADICTS"] >= 20
    row = graph.execute(
        "MATCH (t:Trial)-[:HAS_CRITERION]->(c:Criterion) "
        "WITH t, count(c) AS criteria WHERE criteria <> t.criteriaCount RETURN count(t) AS off"
    ).single()
    assert row["off"] == 0


def test_drug_classes_and_biomarker_statuses_are_linked(graph: relate.Connection) -> None:
    classes = [
        row["name"]
        for row in graph.execute(
            "MATCH p = (:Concept {id: $id})-[:BROADER]->{1,4}(k:Concept) "
            "RETURN k.name AS name ORDER BY length(p)",
            {"id": "drug:pembrolizumab"},
        )
    ]
    assert classes == ["PD-1/PD-L1 inhibitor", "Immunotherapy", "Systemic anticancer therapy"]

    opposite = [
        row["id"]
        for row in graph.execute(
            "MATCH (:Concept {id: $id})-[:CONTRADICTS]->(k:Concept) RETURN k.id AS id ORDER BY id",
            {"id": "bio:HER2:positive"},
        )
    ]
    assert opposite == ["bio:HER2:low", "bio:HER2:negative"]


def test_broader_roll_up_counts_a_trial_for_every_ancestor(graph: relate.Connection) -> None:
    top = {item.condition: item.trials for item in graph_stats(graph, limit=200).top_conditions}

    # 7 breast, 7 lung and 5 colorectal trials; the twentieth has no MeSH condition.
    assert top["Neoplasms"] == 19
    # A trial can study more than one of the three, so these are lower bounds.
    assert top["Breast Neoplasms"] >= 7
    assert top["Carcinoma, Non-Small-Cell Lung"] >= 7
    assert top["Colorectal Neoplasms"] >= 5
    assert top["Lung Neoplasms"] >= 7  # reached only through BROADER
    assert top["Breast Diseases"] >= 7


def test_loading_the_seed_twice_changes_nothing(graph: relate.Connection, seed_dir: Path) -> None:
    first = graph_stats(graph)

    load_seed(graph, seed_dir)

    assert graph_stats(graph) == first


def test_trial_properties_and_site_location(graph: relate.Connection) -> None:
    trial = graph.execute(
        "MATCH (t:Trial) WHERE t.minAgeYears IS NOT NULL "
        "RETURN t.status AS status, t.sex AS sex, t.minAgeYears AS minAge, "
        "size(t.conditions) AS conditions ORDER BY t.nct LIMIT 1"
    ).single()
    assert trial["status"] == "RECRUITING"
    assert trial["sex"] in {"ALL", "MALE", "FEMALE"}
    assert trial["minAge"] >= 0
    assert trial["conditions"] >= 1

    site = graph.execute(
        "MATCH (:Trial)-[a:AT_SITE]->(s:Site) WHERE s.location IS NOT NULL "
        "RETURN s.location.latitude AS lat, s.location.longitude AS lon, a.status AS status "
        "ORDER BY s.id LIMIT 1"
    ).single()
    assert -90 <= site["lat"] <= 90
    assert -180 <= site["lon"] <= 180


def test_vector_and_full_text_search_find_trials(
    graph: relate.Connection, studies20: list[Study], embedder: FakeEmbedder
) -> None:
    target = studies20[3]
    nct = target["protocolSection"]["identificationModule"]["nctId"]

    by_vector = graph.execute(
        "MATCH (t:Trial) SEARCH t IN (VECTOR INDEX trial_embedding FOR $v LIMIT 1) "
        "SCORE AS score RETURN t.nct AS nct, score",
        {"v": embedder.encode([trial_text(target)])[0].tolist()},
    ).single()
    assert by_vector["nct"] == nct
    assert by_vector["score"] > 0.99  # the 8-bit export barely moves the vector

    by_text = [
        row["nct"]
        for row in graph.execute(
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
