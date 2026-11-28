"""Trial fetch: query, paging, files on disk, the manifest, and re-runs that do nothing."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from pipeline.config import Settings
from pipeline.fetch_trials import (
    ADVANCED_FILTER,
    FIELDS,
    PAGE_SIZE,
    FetchResult,
    Study,
    build_params,
    condition_mesh_ids,
    fetch_trials,
    intervention_mesh_ids,
    load_manifest,
    nct_id,
    snapshot_studies,
)

FIXTURE = Path(__file__).parent / "fixtures" / "ctgov_studies.json"
FETCHED_AT = datetime(2026, 11, 28, 9, 30, tzinfo=UTC)


@pytest.fixture
def studies() -> list[Study]:
    """Two real studies, as the API returned them for the project's field list."""
    loaded: list[Study] = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return loaded


def study(number: int) -> Study:
    """A minimal study with a valid NCT number."""
    return {"protocolSection": {"identificationModule": {"nctId": f"NCT{number:08d}"}}}


class FakeCtGov:
    """Serves ``/version`` and paged ``/studies`` answers, and records every request."""

    def __init__(self, pages: dict[str, list[list[Study]]]) -> None:
        self.pages = pages
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path.endswith("/version"):
            body: dict[str, Any] = {"apiVersion": "2.0.5", "dataTimestamp": "2026-11-27T10:00:05"}
            return httpx.Response(200, json=body)
        params = request.url.params
        pages = self.pages[params["query.cond"]]
        index = int(params.get("pageToken", "0"))
        body = {"studies": pages[index]}
        if "pageToken" not in params:
            body["totalCount"] = sum(len(page) for page in pages)
        if index + 1 < len(pages):
            body["nextPageToken"] = str(index + 1)
        return httpx.Response(200, json=body)

    @property
    def study_requests(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.path.endswith("/studies")]


def run(settings: Settings, api: FakeCtGov, *, refresh: bool = False) -> FetchResult:
    return fetch_trials(
        settings,
        refresh=refresh,
        transport=httpx.MockTransport(api),
        sleep=lambda _: None,
        now=lambda: FETCHED_AT,
    )


def focus(settings: Settings, *conditions: str) -> Settings:
    return settings.model_copy(update={"focus_conditions": conditions})


def test_first_page_params_ask_for_recruiting_interventional_trials() -> None:
    params = build_params("breast cancer")

    assert params["query.cond"] == "breast cancer"
    assert params["filter.overallStatus"] == "RECRUITING"
    assert params["filter.advanced"] == ADVANCED_FILTER == "AREA[StudyType]INTERVENTIONAL"
    assert params["pageSize"] == PAGE_SIZE == 1000
    assert params["fields"] == ",".join(FIELDS)
    assert params["countTotal"] == "true"
    assert "pageToken" not in params


def test_later_page_params_carry_the_token() -> None:
    params = build_params("breast cancer", "abc")

    assert params["pageToken"] == "abc"
    assert "countTotal" not in params


def test_fixture_studies_parse(studies: list[Study]) -> None:
    first, second = studies

    assert nct_id(first) == "NCT06512207"
    assert condition_mesh_ids(first) == ["D002289"]
    assert intervention_mesh_ids(first) == ["D016729", "C000632826", "C000711728"]
    assert nct_id(second) == "NCT05378334"
    assert condition_mesh_ids(second) == ["D002289"]
    assert intervention_mesh_ids(second) == ["D004358"]


def test_a_study_without_derived_terms_has_no_mesh_ids() -> None:
    assert condition_mesh_ids(study(1)) == []
    assert intervention_mesh_ids(study(1)) == []


@pytest.mark.parametrize("bad", [{}, {"protocolSection": {}}, {"nctId": "NCT1"}])
def test_a_study_without_a_valid_nct_number_is_rejected(bad: Study) -> None:
    with pytest.raises(ValueError, match="NCT number"):
        nct_id(bad)


def test_nct_number_cannot_leave_the_trials_folder() -> None:
    crafted = {"protocolSection": {"identificationModule": {"nctId": "../../NCT00000001"}}}

    with pytest.raises(ValueError, match="NCT number"):
        nct_id(crafted)


def test_fetch_follows_pages_and_writes_one_file_per_study(
    settings: Settings, studies: list[Study]
) -> None:
    api = FakeCtGov({"lung": [[studies[0]], [studies[1]]]})

    result = run(focus(settings, "lung"), api)

    assert result.written == 2
    assert result.kept == 0
    assert not result.up_to_date
    assert [r.url.params.get("pageToken") for r in api.study_requests] == [None, "1"]
    files = sorted(path.name for path in settings.trials_dir.iterdir())
    assert files == ["NCT05378334.json", "NCT06512207.json"]
    on_disk = json.loads((settings.trials_dir / "NCT06512207.json").read_text(encoding="utf-8"))
    assert on_disk == studies[0]


def test_manifest_records_the_snapshot(settings: Settings, studies: list[Study]) -> None:
    api = FakeCtGov({"lung": [studies]})

    run(focus(settings, "lung"), api)

    manifest = json.loads(settings.trials_manifest_path.read_text(encoding="utf-8"))
    assert manifest["fetchedAt"] == "2026-11-28T09:30:00+00:00"
    assert manifest["apiVersion"] == "2.0.5"
    assert manifest["dataTimestamp"] == "2026-11-27T10:00:05"
    assert manifest["count"] == 2
    assert manifest["countByCondition"] == {"lung": 2}
    assert manifest["nctIds"] == ["NCT05378334", "NCT06512207"]
    assert manifest["query"] == {
        "conditions": ["lung"],
        "overallStatus": "RECRUITING",
        "advancedFilter": "AREA[StudyType]INTERVENTIONAL",
        "apiFields": list(FIELDS),
    }


def test_a_study_under_two_conditions_is_stored_once(settings: Settings) -> None:
    api = FakeCtGov({"lung": [[study(1), study(2)]], "breast": [[study(2), study(3)]]})

    result = run(focus(settings, "lung", "breast"), api)

    assert result.written == 3
    assert result.manifest.count == 3
    assert result.manifest.count_by_condition == {"lung": 2, "breast": 2}


def test_a_second_run_does_nothing(settings: Settings) -> None:
    api = FakeCtGov({"lung": [[study(1), study(2)]]})
    settings = focus(settings, "lung")
    first = run(settings, api)
    requests_after_first = len(api.requests)

    second = run(settings, api)

    assert second.up_to_date
    assert second.written == 0
    assert second.kept == 2
    assert second.manifest == first.manifest
    assert len(api.requests) == requests_after_first


def test_a_missing_file_is_fetched_again_and_the_rest_are_kept(settings: Settings) -> None:
    api = FakeCtGov({"lung": [[study(1), study(2)]]})
    settings = focus(settings, "lung")
    run(settings, api)
    (settings.trials_dir / "NCT00000002.json").unlink()

    result = run(settings, api)

    assert (result.written, result.kept) == (1, 1)
    assert (settings.trials_dir / "NCT00000002.json").exists()


def test_a_changed_focus_set_fetches_again_without_overwriting(settings: Settings) -> None:
    api = FakeCtGov({"lung": [[study(1)]], "breast": [[study(1), study(2)]]})
    run(focus(settings, "lung"), api)
    existing = settings.trials_dir / "NCT00000001.json"
    existing.write_text('{"edited": true}\n', encoding="utf-8")

    result = run(focus(settings, "breast"), api)

    assert (result.written, result.kept) == (1, 1)
    assert json.loads(existing.read_text(encoding="utf-8")) == {"edited": True}
    assert result.manifest.query.conditions == ("breast",)


def test_refresh_downloads_and_overwrites_everything(settings: Settings) -> None:
    api = FakeCtGov({"lung": [[study(1), study(2)]]})
    settings = focus(settings, "lung")
    run(settings, api)
    existing = settings.trials_dir / "NCT00000001.json"
    existing.write_text('{"edited": true}\n', encoding="utf-8")

    result = run(settings, api, refresh=True)

    assert (result.written, result.kept) == (2, 0)
    assert json.loads(existing.read_text(encoding="utf-8")) == study(1)


def test_snapshot_studies_reads_the_manifest_list_in_order(settings: Settings) -> None:
    api = FakeCtGov({"lung": [[study(2), study(1)]]})
    result = run(focus(settings, "lung"), api)
    # A file left over from an older snapshot is not part of this one.
    (settings.trials_dir / "NCT00000009.json").write_text("{}", encoding="utf-8")

    loaded = list(snapshot_studies(settings, result.manifest))

    assert [nct_id(item) for item in loaded] == ["NCT00000001", "NCT00000002"]


def test_load_manifest_is_none_when_missing_or_broken(settings: Settings) -> None:
    assert load_manifest(settings) is None

    settings.trials_manifest_path.parent.mkdir(parents=True)
    settings.trials_manifest_path.write_text("not json", encoding="utf-8")
    assert load_manifest(settings) is None

    settings.trials_manifest_path.write_text('{"count": 1}', encoding="utf-8")
    assert load_manifest(settings) is None
