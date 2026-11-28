"""MeSH tree: streaming parse, parent logic from tree numbers, pruning, and re-runs."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import httpx
import pytest

from pipeline.config import Settings
from pipeline.fetch_mesh import (
    Descriptor,
    MeshResult,
    MissingTrialsError,
    broader_edges,
    fetch_mesh,
    iter_descriptors,
    load_all_descriptors,
    parent_tree_number,
    with_ancestors,
)
from pipeline.fetch_trials import FIELDS, SnapshotQuery, Study, TrialsManifest
from pipeline.jsonio import write_json

FIXTURE = Path(__file__).parent / "fixtures" / "mesh_tiny.xml"

BREAST_NEOPLASMS = "D001943"
LEUPROLIDE = "D016729"
DRUG_THERAPY = "D004358"  # branch E: a procedure
SINTILIMAB = "C000632826"  # a supplementary record, not a descriptor


@pytest.fixture
def descriptors() -> list[Descriptor]:
    return list(iter_descriptors(FIXTURE))


class FakeNlm:
    """Serves the tiny MeSH file, gzipped, and counts the downloads."""

    def __init__(self) -> None:
        self.urls: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.urls.append(str(request.url))
        packed = gzip.compress(FIXTURE.read_bytes(), mtime=0)
        # Like the real server, which labels the .gz file with a gzip Content-Encoding.
        return httpx.Response(
            200, stream=httpx.ByteStream(packed), headers={"Content-Encoding": "x-gzip"}
        )


def write_snapshot(settings: Settings, studies: list[Study], fetched_at: str) -> None:
    """Put a trial snapshot on disk, as ``fetch_trials`` would."""
    ids = []
    for item in studies:
        study_id = item["protocolSection"]["identificationModule"]["nctId"]
        ids.append(study_id)
        write_json(settings.trials_dir / f"{study_id}.json", item)
    manifest = TrialsManifest(
        fetched_at=fetched_at,
        source="test",
        api_version=None,
        data_timestamp=None,
        query=SnapshotQuery(
            conditions=settings.focus_conditions,
            overall_status="RECRUITING",
            advanced_filter="",
            api_fields=FIELDS,
        ),
        count=len(ids),
        count_by_condition={},
        nct_ids=tuple(sorted(ids)),
    )
    write_json(settings.trials_manifest_path, manifest.to_json())


def study(number: int, conditions: list[str], interventions: list[str]) -> Study:
    return {
        "protocolSection": {"identificationModule": {"nctId": f"NCT{number:08d}"}},
        "derivedSection": {
            "conditionBrowseModule": {"meshes": [{"id": i, "term": i} for i in conditions]},
            "interventionBrowseModule": {"meshes": [{"id": i, "term": i} for i in interventions]},
        },
    }


def run(settings: Settings, nlm: FakeNlm, *, refresh: bool = False) -> MeshResult:
    return fetch_mesh(
        settings, refresh=refresh, transport=httpx.MockTransport(nlm), sleep=lambda _: None
    )


@pytest.mark.parametrize(
    ("tree_number", "parent"),
    [
        ("C04.588.180", "C04.588"),
        ("C04.588", "C04"),
        ("C04", None),
        ("D06.472.699.327.740.320", "D06.472.699.327.740"),
    ],
)
def test_parent_tree_number(tree_number: str, parent: str | None) -> None:
    assert parent_tree_number(tree_number) == parent


def test_parse_keeps_only_branches_c_and_d(descriptors: list[Descriptor]) -> None:
    by_id = {item.mesh_id: item for item in descriptors}

    assert len(descriptors) == 10
    assert DRUG_THERAPY not in by_id  # only in branch E
    assert by_id["D999999"].tree_numbers == ("D06.472.111",)  # its E number is dropped


def test_parse_reads_name_and_sorted_tree_numbers(descriptors: list[Descriptor]) -> None:
    by_id = {item.mesh_id: item for item in descriptors}

    assert by_id[BREAST_NEOPLASMS] == Descriptor(
        mesh_id=BREAST_NEOPLASMS,
        name="Breast Neoplasms",
        tree_numbers=("C04.588.180", "C17.800.090.500"),
        synonyms=("Breast Cancer", "Mammary Carcinoma, Human", "Tumors, Breast"),
    )


def test_parse_ignores_descriptors_mentioned_inside_a_record(
    descriptors: list[Descriptor],
) -> None:
    by_id = {item.mesh_id: item for item in descriptors}

    # Leuprolide's record refers to D018931; that reference is not a record of its own.
    assert by_id[LEUPROLIDE].name == "Leuprolide"
    assert "D018931" not in by_id


def test_parse_reads_a_gzipped_file_the_same_way(
    descriptors: list[Descriptor], tmp_path: Path
) -> None:
    archive = tmp_path / "desc.gz"
    archive.write_bytes(gzip.compress(FIXTURE.read_bytes()))

    assert list(iter_descriptors(archive)) == descriptors


def test_broader_edges_follow_every_tree_number(descriptors: list[Descriptor]) -> None:
    edges = broader_edges(descriptors)

    # Breast Neoplasms sits in two trees, so it has two parents.
    assert (BREAST_NEOPLASMS, "D009371") in edges  # Neoplasms by Site
    assert (BREAST_NEOPLASMS, "D001941") in edges  # Breast Diseases
    assert ("D001941", "D012871") in edges  # Breast Diseases -> Skin Diseases
    assert ("D012871", "D017437") in edges  # Skin Diseases -> Skin and Connective Tissue
    assert ("D009371", "D009369") in edges  # Neoplasms by Site -> Neoplasms
    assert (LEUPROLIDE, "D006728") in edges  # Leuprolide -> Hormones
    assert edges == sorted(set(edges))
    # Top-level terms, and terms whose parent is not in the file, have no parent link.
    assert not [edge for edge in edges if edge[0] in {"D009369", "D017437", "D006728"}]


def test_with_ancestors_keeps_seeds_and_all_their_ancestors(
    descriptors: list[Descriptor],
) -> None:
    kept = with_ancestors([BREAST_NEOPLASMS, "D0000000"], descriptors)

    assert [item.mesh_id for item in kept] == [
        "D001941",  # Breast Diseases
        "D001943",  # Breast Neoplasms
        "D009369",  # Neoplasms
        "D009371",  # Neoplasms by Site
        "D012871",  # Skin Diseases
        "D017437",  # Skin and Connective Tissue Diseases
    ]


def test_fetch_mesh_writes_the_terms_the_trials_use(settings: Settings) -> None:
    write_snapshot(
        settings,
        [
            study(1, [BREAST_NEOPLASMS], [LEUPROLIDE, SINTILIMAB]),
            study(2, [BREAST_NEOPLASMS], [DRUG_THERAPY]),
        ],
        "2026-11-28T09:30:00+00:00",
    )
    nlm = FakeNlm()

    result = run(settings, nlm)

    assert not result.up_to_date
    assert nlm.urls == ["https://nlmpubs.nlm.nih.gov/projects/mesh/MESH_FILES/xmlmesh/desc2026.gz"]
    written = json.loads(settings.mesh_tree_path.read_text(encoding="utf-8"))
    assert [item["meshId"] for item in written["descriptors"]] == [
        "D001941",
        "D001943",
        "D006728",  # Hormones, the parent of Leuprolide
        "D009369",
        "D009371",
        "D012871",
        "D016729",  # Leuprolide
        "D017437",
    ]
    assert written["descriptors"][1] == {
        "meshId": "D001943",
        "name": "Breast Neoplasms",
        "treeNumbers": ["C04.588.180", "C17.800.090.500"],
        "synonyms": ["Breast Cancer", "Mammary Carcinoma, Human", "Tumors, Breast"],
    }
    source = written["source"]
    assert source["meshYear"] == 2026
    assert source["trialsFetchedAt"] == "2026-11-28T09:30:00+00:00"
    assert source["trialCount"] == 2
    assert len(source["sha256"]) == 64


def test_a_second_run_does_nothing(settings: Settings) -> None:
    write_snapshot(settings, [study(1, [BREAST_NEOPLASMS], [])], "2026-11-28T09:30:00+00:00")
    nlm = FakeNlm()
    first = run(settings, nlm)
    settings.mesh_tree_path.write_text(
        settings.mesh_tree_path.read_text(encoding="utf-8") + "\n", encoding="utf-8"
    )
    marked = settings.mesh_tree_path.read_bytes()

    second = run(settings, nlm)

    assert second.up_to_date
    assert second.tree == first.tree
    assert len(nlm.urls) == 1  # the MeSH file is not downloaded again
    assert settings.mesh_tree_path.read_bytes() == marked  # and the tree is not rewritten


def test_a_new_trial_snapshot_rebuilds_the_tree(settings: Settings) -> None:
    write_snapshot(settings, [study(1, [BREAST_NEOPLASMS], [])], "2026-11-28T09:30:00+00:00")
    nlm = FakeNlm()
    first = run(settings, nlm)
    write_snapshot(settings, [study(1, [], [LEUPROLIDE])], "2026-12-01T08:00:00+00:00")

    second = run(settings, nlm)

    assert not second.up_to_date
    assert len(first.tree.descriptors) == 6
    assert [item.mesh_id for item in second.tree.descriptors] == ["D006728", "D016729"]
    assert len(nlm.urls) == 1


def test_refresh_gives_the_same_file_byte_for_byte(settings: Settings) -> None:
    write_snapshot(
        settings, [study(1, [BREAST_NEOPLASMS], [LEUPROLIDE])], "2026-11-28T09:30:00+00:00"
    )
    nlm = FakeNlm()
    run(settings, nlm)
    before = settings.mesh_tree_path.read_bytes()

    result = run(settings, nlm, refresh=True)

    assert not result.up_to_date
    assert len(nlm.urls) == 2
    assert settings.mesh_tree_path.read_bytes() == before


def test_without_a_trial_snapshot_it_says_what_to_run(settings: Settings) -> None:
    with pytest.raises(MissingTrialsError, match="make data"):
        run(settings, FakeNlm())


def test_terms_named_by_parsed_criteria_are_kept_with_their_ancestors(settings: Settings) -> None:
    write_snapshot(settings, [study(1, [], [])], "2026-11-28T09:30:00+00:00")
    nlm = FakeNlm()
    before = run(settings, nlm)
    settings.criteria_dir.mkdir(parents=True)
    line = {"nct": "NCT00000001", "criteria": [{"concepts": ["mesh:D001943", "bio:HER2:positive"]}]}
    (settings.criteria_dir / "01.jsonl").write_text(json.dumps(line) + "\n", encoding="utf-8")

    after = run(settings, nlm)

    assert before.tree.descriptors == ()
    assert not after.up_to_date  # new criteria mean a rebuild
    assert BREAST_NEOPLASMS in {item.mesh_id for item in after.tree.descriptors}
    assert len(after.tree.descriptors) == 6
    assert after.tree.source.criteria_terms == 1


def test_every_descriptor_is_cached_for_the_criteria_parser(settings: Settings) -> None:
    write_snapshot(settings, [study(1, [BREAST_NEOPLASMS], [])], "2026-11-28T09:30:00+00:00")

    run(settings, FakeNlm())

    everything = load_all_descriptors(settings)
    assert everything is not None
    assert len(everything) == 10  # all of C and D, not only what the trials use
