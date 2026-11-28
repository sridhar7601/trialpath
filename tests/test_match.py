"""The matcher: patient parameters, criterion states, verdicts, ranking and evidence."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import relate

from pipeline.config import REPO_ROOT
from pipeline.graph import apply_schema
from pipeline.match import (
    CriterionCheck,
    Matcher,
    Patient,
    load_patient,
    patient_params,
    search_text,
    verdict_for,
)
from pipeline.queries import statement

PATIENTS = sorted((REPO_ROOT / "data" / "patients").glob("*.json"))
GOLDEN = Path(__file__).parent / "fixtures" / "golden_matches.json"


def make_patient(**changes: Any) -> Patient:
    base: dict[str, Any] = {
        "id": "test",
        "label": "Test patient",
        "summary": "HER2-positive breast cancer after trastuzumab",
        "age": 50,
        "sex": "FEMALE",
        "location": {"label": "Chennai", "latitude": 13.08, "longitude": 80.27},
        "conditions": [{"meshId": "D064726", "name": "Triple Negative Breast Neoplasms"}],
        "biomarkers": {"HER2": "positive"},
        "priorTherapies": ["drug:trastuzumab"],
        "ecog": 1,
    }
    return Patient.model_validate({**base, **changes})


def criterion(number: int, kind: str, **fields: Any) -> dict[str, Any]:
    row = {
        "nct": "NCT00000001", "id": f"NCT00000001:{number:03d}", "kind": kind,
        "category": "other", "text": f"criterion {number}", "negated": False, "measure": None,
        "operator": None, "value": None, "unit": None, "window": None, "hedge": None,
    }  # fmt: skip
    return {**row, **fields}


@pytest.fixture
def tiny() -> Iterator[relate.Connection]:
    """One trial whose criteria cover every way a criterion can be judged."""
    conn = relate.connect(":memory:")
    apply_schema(conn)

    def load(query: str, rows: list[dict[str, Any]]) -> None:
        conn.execute(statement(query), {"rows": rows}).consume()

    load("load_conditions", [
        {"meshId": "D009371", "name": "Neoplasms by Site", "treeNumbers": ["C04.588"]},
        {"meshId": "D001943", "name": "Breast Neoplasms", "treeNumbers": ["C04.588.180"]},
        {"meshId": "D064726", "name": "Triple Negative Breast Neoplasms",
         "treeNumbers": ["C04.588.180.788"]},
    ])  # fmt: skip
    load("load_broader", [
        {"child": "D001943", "parent": "D009371"},
        {"child": "D064726", "parent": "D001943"},
    ])  # fmt: skip
    load("load_concepts", [
        {"id": "mesh:D001943", "name": "Breast Neoplasms", "kind": "condition"},
        {"id": "bio:HER2:positive", "name": "HER2 positive", "kind": "biomarker"},
        {"id": "bio:HER2:negative", "name": "HER2 negative", "kind": "biomarker"},
        {"id": "drug:trastuzumab", "name": "Trastuzumab", "kind": "drug"},
        {"id": "drug:anti_her2", "name": "HER2-targeted therapy", "kind": "drug"},
        {"id": "cond:brain_metastases", "name": "Brain metastases", "kind": "condition"},
    ])  # fmt: skip
    load("load_concept_broader", [{"child": "drug:trastuzumab", "parent": "drug:anti_her2"}])
    load("load_same_as", [{"id": "mesh:D001943", "meshId": "D001943"}])
    load("load_contradicts", [
        {"id": "bio:HER2:positive", "other": "bio:HER2:negative"},
        {"id": "bio:HER2:negative", "other": "bio:HER2:positive"},
    ])  # fmt: skip
    vector = [1.0] + [0.0] * 383
    load("load_trials", [{
        "nct": "NCT00000001", "title": "A breast cancer trial", "briefSummary": "Summary",
        "phase": "PHASE2", "status": "RECRUITING", "minAgeYears": 18.0, "maxAgeYears": 75.0,
        "sex": "FEMALE", "healthyVolunteers": False, "conditions": ["Breast Cancer"],
        "criteriaCount": 9, "embedding": vector,
    }])  # fmt: skip
    load("load_studies", [{"nct": "NCT00000001", "meshId": "D001943"}])
    load("load_sites", [
        {"id": "s1", "facility": "Near", "city": "Bengaluru", "state": "", "country": "India",
         "latitude": 12.97, "longitude": 77.59},
        {"id": "s2", "facility": "Far", "city": "Boston", "state": "", "country": "United States",
         "latitude": 42.36, "longitude": -71.06},
        {"id": "s3", "facility": "Closed", "city": "Chennai", "state": "", "country": "India",
         "latitude": 13.08, "longitude": 80.27},
    ])  # fmt: skip
    load("load_at_site", [
        {"nct": "NCT00000001", "siteId": "s1", "status": "RECRUITING"},
        {"nct": "NCT00000001", "siteId": "s2", "status": "RECRUITING"},
        {"nct": "NCT00000001", "siteId": "s3", "status": "COMPLETED"},
    ])  # fmt: skip
    load("load_criteria", [
        criterion(1, "INCLUSION"),  # about breast cancer: the patient has a narrower form
        criterion(2, "INCLUSION"),  # needs HER2 negative: the patient is HER2 positive
        criterion(3, "EXCLUSION"),  # no HER2-targeted therapy: the patient had trastuzumab
        criterion(4, "EXCLUSION"),  # brain metastases: nothing known
        criterion(5, "INCLUSION", measure="ECOG", operator="<=", value=1.0),
        criterion(6, "EXCLUSION", window="within 4 weeks"),  # as 3, with a time window
        criterion(7, "INCLUSION", negated=True),  # "no prior trastuzumab"
        criterion(8, "INCLUSION", hedge="cohort"),  # as 2, in one of several cohorts
        criterion(9, "EXCLUSION"),  # excludes HER2 negative: the patient is positive
    ])  # fmt: skip
    load("load_about", [
        {"criterionId": "NCT00000001:001", "conceptId": "mesh:D001943"},
        {"criterionId": "NCT00000001:002", "conceptId": "bio:HER2:negative"},
        {"criterionId": "NCT00000001:003", "conceptId": "drug:anti_her2"},
        {"criterionId": "NCT00000001:004", "conceptId": "cond:brain_metastases"},
        {"criterionId": "NCT00000001:006", "conceptId": "drug:anti_her2"},
        {"criterionId": "NCT00000001:007", "conceptId": "drug:trastuzumab"},
        {"criterionId": "NCT00000001:008", "conceptId": "bio:HER2:negative"},
        {"criterionId": "NCT00000001:009", "conceptId": "bio:HER2:negative"},
    ])  # fmt: skip
    try:
        yield conn
    finally:
        conn.close()


def states(conn: relate.Connection, patient: Patient) -> dict[int, str]:
    explained = Matcher(conn).explain(patient, "NCT00000001")
    assert explained is not None
    return {int(check.id[-3:]): check.state for check in explained.criteria}


def test_patient_params_derive_what_follows_from_the_biomarkers() -> None:
    patient = make_patient(
        conditions=[{"meshId": "D001943", "name": "Breast Neoplasms"}],
        biomarkers={"ER": "negative", "PR": "negative", "HER2": "negative"},
        labs={"ANC": 2.0},
    )
    params = patient_params(patient)

    assert params["conditionMeshIds"] == ["D001943", "D064726"]  # triple negative
    assert "bio:HR:negative" in params["conceptIds"]
    assert params["measures"] == {"ANC": 2.0, "ECOG": 1}
    assert (params["age"], params["sex"]) == (50, "FEMALE")


def test_search_text_is_plain_words_without_query_operators() -> None:
    text = search_text(make_patient(summary="HER2+ breast cancer AND (NOT lung) *"))

    assert text == "her2 breast cancer not lung triple negative neoplasms"


def test_every_way_a_criterion_can_be_judged(tiny: relate.Connection) -> None:
    assert states(tiny, make_patient()) == {
        1: "MET",  # reached through BROADER and SAME_AS
        2: "VIOLATED",  # contradicted
        3: "VIOLATED",  # trastuzumab is a HER2-targeted therapy
        4: "UNKNOWN",  # no evidence is not a violation
        5: "MET",
        6: "UNKNOWN",  # the time window cannot be judged
        7: "VIOLATED",  # the criterion denies what the patient has
        8: "UNKNOWN",  # a cohort requirement
        9: "MET",  # an exclusion the patient is known not to meet
    }


def test_number_thresholds(tiny: relate.Connection) -> None:
    assert states(tiny, make_patient(ecog=2))[5] == "VIOLATED"
    assert states(tiny, make_patient(ecog=None))[5] == "UNKNOWN"


def test_a_patient_without_the_facts_gets_unknown_not_violated(tiny: relate.Connection) -> None:
    bare = make_patient(biomarkers={}, priorTherapies=[], ecog=None)

    assert set(states(tiny, bare).values()) == {"MET", "UNKNOWN"}
    result = Matcher(tiny).match(bare)
    assert result.matches[0].verdict == "ELIGIBLE"


def test_explain_gives_the_path_behind_each_judgement(tiny: relate.Connection) -> None:
    explained = Matcher(tiny).explain(make_patient(), "NCT00000001")
    assert explained is not None
    paths = {int(check.id[-3:]): check for check in explained.criteria}

    assert paths[1].path == (
        "Triple Negative Breast Neoplasms", "Breast Neoplasms", "Breast Neoplasms",
    )  # fmt: skip
    assert paths[1].path_rels == ("BROADER", "SAME_AS")
    assert paths[3].path == ("Trastuzumab", "HER2-targeted therapy")
    assert paths[2].path == ("HER2 positive", "HER2 negative")
    assert paths[2].path_rels == ("CONTRADICTS",)
    assert paths[4].path == ()
    assert "ECOG 1 vs <= 1" in paths[5].reason
    assert explained.route.via == ("Triple Negative Breast Neoplasms", "Breast Neoplasms")
    assert Matcher(tiny).explain(make_patient(), "NCT99999999") is None


def test_match_ranks_and_finds_the_nearest_recruiting_site(tiny: relate.Connection) -> None:
    result = Matcher(tiny).match(make_patient(), [1.0] + [0.0] * 383)
    match = result.matches[0]

    assert (result.candidates, result.checked, result.excluded) == (1, 1, 1)
    assert match.verdict == "EXCLUDED"
    assert (match.met, match.violated, match.unknown) == (3, 3, 3)
    assert match.route.hops == 1
    assert match.route.vector_rank == 0
    # The closest site is not recruiting, so the next one is listed first.
    assert [site.city for site in match.sites] == ["Bengaluru", "Boston"]
    assert 280 < match.sites[0].km < 300


def test_hard_filters_remove_a_trial(tiny: relate.Connection) -> None:
    matcher = Matcher(tiny)

    assert matcher.match(make_patient(age=80)).candidates == 0
    assert matcher.match(make_patient(sex="MALE")).candidates == 0
    assert matcher.match(make_patient(age=75)).candidates == 1


def check(state: str, text: str) -> CriterionCheck:
    return CriterionCheck(id="x", kind="INCLUSION", category="other", text=text, state=state)


@pytest.mark.parametrize(
    ("checks", "verdict", "blocking"),
    [
        ([], "ELIGIBLE", 0),
        ([check("MET", "a"), check("UNKNOWN", "b")], "ELIGIBLE", 0),
        ([check("MET", "a"), check("VIOLATED", "b")], "NEAR_MISS", 1),
        # Two atomic criteria from the same sentence are one thing to change.
        ([check("VIOLATED", "b"), check("VIOLATED", "b")], "NEAR_MISS", 1),
        ([check("VIOLATED", "a"), check("VIOLATED", "b")], "EXCLUDED", 2),
    ],
)
def test_verdicts(checks: list[CriterionCheck], verdict: str, blocking: int) -> None:
    found, behind = verdict_for(checks)

    assert found == verdict
    assert len(behind) == blocking


def test_demo_patients_are_valid_and_fictional() -> None:
    assert len(PATIENTS) == 3
    for path in PATIENTS:
        patient = load_patient(path)
        assert patient.label.startswith("Fictional patient")
        assert patient.conditions


def test_demo_patients_on_the_fixture_graph_match_the_golden_file(
    graph: relate.Connection,
) -> None:
    matcher = Matcher(graph)
    found = {}
    for path in PATIENTS:
        patient = load_patient(path)
        result = matcher.match(patient, limit=50)
        found[patient.id] = {m.nct: m.verdict for m in result.matches}
        for match in result.matches:
            # Every verdict carries its evidence.
            assert match.route.via
            assert (match.verdict == "ELIGIBLE") == (not match.blocking)
            assert all(block.text for block in match.blocking)

    assert found == json.loads(GOLDEN.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "name", ["match_candidates", "match_hybrid", "check_criteria", "nearest_sites",
             "trial_cards", "explain_paths"],
)  # fmt: skip
def test_match_queries_pass_explain(graph: relate.Connection, name: str) -> None:
    patient = patient_params(make_patient())
    params = {
        "patient": patient,
        "ncts": ["NCT00000001"],
        "nct": "NCT00000001",
        "limit": 10,
        "k": 10,
        "text": "breast",
        "embedding": [1.0] + [0.0] * 383,
    }
    summary = graph.execute("EXPLAIN " + statement(name), params).consume()

    assert summary.plan is not None
    # Relate 1.4.0 also reports the keys of a map (the $patient parameter, a map built in
    # the query) as unknown property keys. Those are expected; any other name would be a
    # misspelt label, type or property in the query.
    map_keys = {*patient, "hops", "via"}
    for note in summary.notifications:
        assert note["title"] == "Unknown property key", note
        assert any(f"`{key}`" in note["description"] for key in map_keys), note
