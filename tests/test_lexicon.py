"""The concept tagger: diseases, drugs and their classes, biomarker status, negation."""

from __future__ import annotations

import pytest

from pipeline.lexicon import Lexicon


def tagged(lexicon: Lexicon, text: str) -> list[str]:
    return [m.concept_id + ("!" if m.negated else "") for m in lexicon.tag(text)]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Histologically confirmed HER2-positive (IHC 3+ or ISH+) metastatic breast cancer",
            ["bio:HER2:positive", "cond:metastatic", "mesh:D001943"],
        ),
        ("HR+/HER2- breast cancer", ["bio:HR:positive", "bio:HER2:negative", "mesh:D001943"]),
        (
            "ER/PR positive, HER2 negative",
            ["bio:ER:positive", "bio:PR:positive", "bio:HER2:negative"],
        ),
        ("HER2-low (IHC 1+ or 2+/ISH-negative)", ["bio:HER2:low"]),
        ("positive for HER2 overexpression", ["bio:HER2:positive"]),
        ("Documented EGFR exon 19 deletion or L858R mutation", ["bio:EGFR:mutated"]),
        (
            "EGFR wild-type and ALK-negative NSCLC",
            ["bio:EGFR:wildtype", "bio:ALK:negative", "mesh:D002289"],
        ),
        ("KRAS G12C mutation", ["bio:KRAS_G12C:mutated"]),
        ("BRAF V600E mutant colorectal cancer", ["bio:BRAF_V600E:mutated", "mesh:D015179"]),
        ("Tumors that are MSI-H or dMMR", ["bio:MSI:high", "bio:MSI:high"]),
        ("microsatellite stable (MSS) disease", ["bio:MSI:stable", "bio:MSI:stable"]),
    ],
)
def test_biomarker_status(lexicon: Lexicon, text: str, expected: list[str]) -> None:
    assert tagged(lexicon, text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "any ER status, any HER2 status",
        "HER2 testing must be performed locally",
        "The partial response (PR) was confirmed in the ER",
        "regardless of PD-L1 expression",
    ],
)
def test_a_biomarker_named_without_a_status_is_not_tagged(lexicon: Lexicon, text: str) -> None:
    assert tagged(lexicon, text) == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Prior treatment with trastuzumab deruxtecan or other anti-HER2 ADC",
            ["drug:tdxd", "drug:anti_her2", "drug:adc"],
        ),
        (
            "Known brain metastases or leptomeningeal disease",
            ["cond:brain_metastases", "cond:leptomeningeal"],
        ),
        ("Pregnant or breast-feeding women", ["status:pregnant", "status:breastfeeding"]),
        ("History of interstitial lung disease or pneumonitis", ["mesh:D017563", "mesh:D011014"]),
        ("Triple-negative breast cancer (TNBC)", ["mesh:D064726", "mesh:D064726"]),
        ("Patients with early-stage disease", ["cond:early_stage"]),
    ],
)
def test_drugs_conditions_and_states(lexicon: Lexicon, text: str, expected: list[str]) -> None:
    assert tagged(lexicon, text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("No prior anti-PD-1 therapy", ["drug:anti_pd1_pdl1!"]),
        (
            "No known EGFR mutations or ALK rearrangements",
            ["bio:EGFR:mutated!", "bio:ALK:positive!"],
        ),
        ("No prior treatment with trastuzumab deruxtecan", ["drug:tdxd!"]),
        ("Treatment-naive for advanced disease; osimertinib-naive", ["drug:osimertinib!"]),
        ("Participants must not have previously received osimertinib", ["drug:osimertinib!"]),
        # The denial covers the chemotherapy, not what the chemotherapy was for.
        (
            "Patients must not have received prior chemotherapy for metastatic disease",
            ["tx:chemotherapy!", "cond:metastatic"],
        ),
        ("Prior chemotherapy is required", ["tx:chemotherapy"]),
    ],
)
def test_negation(lexicon: Lexicon, text: str, expected: list[str]) -> None:
    assert tagged(lexicon, text) == expected


def test_general_words_are_not_diseases(lexicon: Lexicon) -> None:
    assert tagged(lexicon, "The disease must be measurable; any cancer or tumor is allowed") == []
    assert "mesh:D009369" not in lexicon.concepts  # "Neoplasms" would match every patient


def test_longest_name_wins(lexicon: Lexicon) -> None:
    assert tagged(lexicon, "non-small cell lung cancer") == ["mesh:D002289"]
    assert tagged(lexicon, "lung cancer") == ["mesh:D008175"]


def test_concept_links(lexicon: Lexicon) -> None:
    concepts = lexicon.concepts

    assert concepts["drug:osimertinib"].broader == ("drug:egfr_tki",)
    assert concepts["bio:KRAS_G12C:mutated"].broader == ("bio:KRAS:mutated",)
    assert "bio:HR:positive" in concepts["bio:ER:positive"].broader
    assert set(concepts["bio:HER2:positive"].contradicts) == {"bio:HER2:negative", "bio:HER2:low"}
    assert concepts["mesh:D001943"].same_as == "D001943"
    assert "cond:metastatic" in concepts["cond:early_stage"].contradicts
