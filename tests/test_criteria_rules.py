"""The rule-based criteria parser: bullets, thresholds, concepts, and what it leaves open."""

from __future__ import annotations

import pytest

from pipeline.criteria_rules import COHORT, TrialCriteria, parse_trial, split_criteria
from pipeline.fetch_trials import Study
from pipeline.lexicon import Lexicon

TEXT = """Inclusion Criteria:

* Histologically confirmed HER2-positive breast cancer
* ECOG performance status 0-1
* Adequate organ function:

  * Absolute neutrophil count \\>= 1,500/mm3
  * Platelets ≥ 100 x 10^9/L and hemoglobin ≥ 90 g/L
  * Total bilirubin ≤ 1.5 x ULN; AST and ALT ≤ 2.5 × ULN
* No prior treatment with trastuzumab deruxtecan

Exclusion Criteria:

1. Known brain metastases
2. Active or uncontrolled infection such as hepatitis B
3. Chemotherapy within 4 weeks before the first dose
4. LVEF \\< 50%
5. Metastatic breast cancer
"""


@pytest.fixture
def parsed(lexicon: Lexicon) -> TrialCriteria:
    return parse_trial("NCT00000001", TEXT, lexicon, own_conditions={"D001943"})


def by_text(parsed: TrialCriteria, fragment: str) -> list[dict[str, object]]:
    return [c.model_dump() for c in parsed.criteria if fragment in c.text]


def test_bullets_are_split_by_section() -> None:
    items = split_criteria(TEXT)

    assert [kind for kind, _, _ in items].count("INCLUSION") == 7
    assert [kind for kind, _, _ in items].count("EXCLUSION") == 5
    assert items[0] == ("INCLUSION", "Histologically confirmed HER2-positive breast cancer", False)
    assert items[-1][1] == "Metastatic breast cancer"


def test_text_without_headers_is_all_inclusion() -> None:
    items = split_criteria("Adults with lung cancer\n\nECOG 0-2")

    assert [kind for kind, _, _ in items] == ["INCLUSION", "INCLUSION"]


def test_text_before_the_first_header_is_skipped() -> None:
    items = split_criteria("Part 1 is closed.\n\nKey Inclusion Criteria:\n\n* Age over 18 years")

    assert items == [("INCLUSION", "Age over 18 years", False)]


def test_children_of_a_none_of_line_are_denied(lexicon: Lexicon) -> None:
    text = "Inclusion Criteria:\n\n* None of the following:\n\n  * Brain metastases\n* ECOG 0-1"
    parsed = parse_trial("NCT00000002", text, lexicon)

    brain = next(c for c in parsed.criteria if c.concepts == ("cond:brain_metastases",))
    assert brain.kind == "INCLUSION"
    assert brain.negated


@pytest.mark.parametrize(
    ("text", "measure", "operator", "value"),
    [
        ("ECOG performance status 0-1", "ECOG", "<=", 1),
        ("ECOG PS of 0, 1, or 2", "ECOG", "<=", 2),
        ("Eastern Cooperative Oncology Group performance status ≤ 2", "ECOG", "<=", 2),
        ("ECOG performance status \\> 2", "ECOG", "<=", 2),  # an exclusion, as a requirement
        ("Karnofsky performance status of at least 70%", "KPS", ">=", 70),
        ("Absolute neutrophil count \\>= 1,500/mm3", "ANC", ">=", 1.5),
        ("ANC ≥ 1.5 x 10^9/L", "ANC", ">=", 1.5),
        ("ANC \\< 1000/µL", "ANC", ">=", 1.0),
        ("Platelet count greater than or equal to 100,000/mm3", "platelets", ">=", 100),
        ("Hemoglobin ≥ 90 g/L", "hemoglobin", ">=", 9),
        ("Haemoglobin \\>= 9.0 g/dL", "hemoglobin", ">=", 9),
        ("Total bilirubin ≤ 1.5 x ULN", "bilirubinXULN", "<=", 1.5),
        ("AST and ALT no more than 2.5 times the upper limit of normal", "astAltXULN", "<=", 2.5),
        ("ALT or AST \\>5 X the upper limit of normal", "astAltXULN", "<=", 5),
        ("Creatinine clearance ≥ 50 mL/min", "creatinineClearance", ">=", 50),
        ("eGFR \\> 60 mL/min/1.73 m2", "creatinineClearance", ">", 60),
        ("LVEF \\< 50%", "LVEF", ">=", 50),
    ],
)
def test_thresholds(lexicon: Lexicon, text: str, measure: str, operator: str, value: float) -> None:
    for heading in ("Inclusion Criteria:", "Exclusion Criteria:"):
        parsed = parse_trial("NCT00000003", f"{heading}\n\n* {text}", lexicon)
        found = [c for c in parsed.criteria if c.measure == measure]

        assert len(found) == 1, parsed.criteria
        assert (found[0].operator, found[0].value) == (operator, value)


def test_egfr_the_gene_is_not_a_kidney_measure(lexicon: Lexicon) -> None:
    parsed = parse_trial("NCT00000004", "Inclusion Criteria:\n\n* EGFR mutation \\> 1%", lexicon)

    assert not [c for c in parsed.criteria if c.measure]


def test_one_bullet_gives_one_criterion_per_threshold(parsed: TrialCriteria) -> None:
    line = by_text(parsed, "Platelets")

    assert {c["measure"] for c in line} == {"platelets", "hemoglobin"}
    assert len({c["text"] for c in line}) == 1


def test_concepts_and_denial(parsed: TrialCriteria) -> None:
    her2 = by_text(parsed, "HER2-positive")
    assert [c["concepts"] for c in her2] == [("bio:HER2:positive",), ("mesh:D001943",)]
    assert her2[0]["category"] == "biomarker"

    tdxd = by_text(parsed, "deruxtecan")[0]
    assert tdxd["concepts"] == ("drug:tdxd",)
    assert tdxd["negated"]
    assert tdxd["category"] == "prior_therapy"


def test_windows_and_hedges_are_marked_not_guessed(parsed: TrialCriteria) -> None:
    assert by_text(parsed, "Known brain metastases")[0]["hedge"] is None
    assert by_text(parsed, "hepatitis B")[0]["hedge"] == "active"
    assert by_text(parsed, "Chemotherapy within")[0]["window"] == "within 4 weeks before"


def test_an_exclusion_naming_the_studied_disease_is_not_linked_to_it(
    parsed: TrialCriteria,
) -> None:
    # "Metastatic breast cancer" in a breast cancer trial excludes metastatic patients,
    # not everyone with breast cancer.
    line = by_text(parsed, "Metastatic breast cancer")

    assert [c["concepts"] for c in line] == [("cond:metastatic",)]


def test_metastatic_next_to_another_concept_is_a_qualifier(lexicon: Lexicon) -> None:
    text = "Exclusion Criteria:\n\n* Metastatic lung cancer\n* Prior therapy for metastatic disease"
    parsed = parse_trial("NCT00000005", text, lexicon)

    assert all("cond:metastatic" not in c.concepts for c in parsed.criteria)


def test_conflicting_biomarker_requirements_are_cohorts(lexicon: Lexicon) -> None:
    text = (
        "Inclusion Criteria:\n\n* Cohort A: HER2-positive disease\n"
        "* Cohort B: HER2-negative disease\n* EGFR mutation"
    )
    parsed = parse_trial("NCT00000006", text, lexicon)
    hedges = {c.concepts[0]: c.hedge for c in parsed.criteria if c.category == "biomarker"}

    assert hedges["bio:HER2:positive"] == COHORT
    assert hedges["bio:HER2:negative"] == COHORT
    assert hedges["bio:EGFR:mutated"] is None


def test_every_criterion_quotes_the_trial_word_for_word(
    studies20: list[Study], criteria20: dict[str, TrialCriteria]
) -> None:
    for study in studies20:
        nct = study["protocolSection"]["identificationModule"]["nctId"]
        original = study["protocolSection"]["eligibilityModule"]["eligibilityCriteria"]
        parsed = criteria20[nct]

        assert parsed.criteria, nct
        assert [c.id for c in parsed.criteria] == [
            f"{nct}:{i:03d}" for i in range(1, len(parsed.criteria) + 1)
        ]
        for criterion in parsed.criteria:
            assert criterion.text in original
