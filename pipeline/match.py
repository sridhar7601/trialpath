"""The matcher: which recruiting trials fit a patient, and why each of the others does not.

Everything is decided by queries in ``queries/``; this module runs them in order and turns
the rows into verdicts. The patient is passed to every query as one ``$patient`` parameter
and is never written to the store, so the store can be opened read-only.

1. Candidates: the graph route (MeSH hierarchy) and the text route (vector + full-text).
2. Hard filters (recruiting, age, sex) are inside the candidate queries.
3. Every criterion of every candidate is judged MET, VIOLATED or UNKNOWN.
4. Verdict: ELIGIBLE (nothing violated), NEAR_MISS (exactly one criterion), EXCLUDED.
5. Rank: eligible first; score = graph proximity + retrieval score + share of MET criteria.
6. Evidence: the route that found the trial, the facts behind each judgement, nearest sites.

Command line: ``trialpath match data/patients/her2_breast.json [--explain NCT...] [--json]``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from pathlib import Path
from typing import Annotated, Any, Literal

import relate
import typer
from pydantic import Field
from rich.console import Console
from rich.table import Table

from pipeline.config import Settings, get_settings
from pipeline.embed import Embedder, MiniLMEmbedder
from pipeline.jsonio import CamelModel, read_json, write_json
from pipeline.queries import QUERIES_DIR, statement

logger = logging.getLogger(__name__)

Verdict = Literal["ELIGIBLE", "NEAR_MISS", "EXCLUDED"]
State = Literal["MET", "VIOLATED", "UNKNOWN"]

BREAST_NEOPLASMS = "D001943"
TRIPLE_NEGATIVE = "D064726"

# How many candidates get their criteria checked, and how many results are returned.
POOL = 200
LIMIT = 20
_VERDICT_ORDER = {"ELIGIBLE": 0, "NEAR_MISS": 1, "EXCLUDED": 2}
_STOP_WORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "have", "in",
        "is", "it", "of", "on", "or", "that", "the", "to", "was", "with", "who", "year", "old",
        "woman", "man", "female", "male", "patient", "history", "after", "before", "prior",
        "now", "no",
    }
)  # fmt: skip


class Location(CamelModel):
    label: str
    latitude: float
    longitude: float


class PatientCondition(CamelModel):
    mesh_id: str
    name: str


class Patient(CamelModel):
    """A fictional patient, as stored in ``data/patients/*.json``."""

    id: str
    label: str
    summary: str
    age: int
    sex: Literal["FEMALE", "MALE"]
    location: Location
    conditions: tuple[PatientCondition, ...]
    biomarkers: dict[str, str] = Field(default_factory=dict)
    prior_therapies: tuple[str, ...] = ()
    other: tuple[str, ...] = ()
    ecog: int | None = None
    labs: dict[str, float] = Field(default_factory=dict)


class CriterionCheck(CamelModel):
    """One criterion of one trial, judged against the patient."""

    id: str
    kind: str
    category: str
    text: str
    state: State
    about: tuple[str, ...] = ()
    because: tuple[str, ...] = ()
    measure: str | None = None
    operator: str | None = None
    value: float | None = None
    unit: str | None = None
    actual: float | None = None
    window: str | None = None
    hedge: str | None = None
    # Filled by `explain`: node names from the patient's fact to the criterion's concept.
    path: tuple[str, ...] = ()
    path_rels: tuple[str, ...] = ()

    @property
    def reason(self) -> str:
        """Why the criterion got its state, in words."""
        if self.measure is not None:
            if self.actual is None:
                return f"needs the patient's {self.measure}"
            unit = f" {self.unit}" if self.unit else ""
            return f"patient {self.measure} {self.actual:g} vs {self.operator} {self.value:g}{unit}"
        if self.because:
            return f"patient has: {', '.join(self.because)}"
        if self.about:
            return f"no patient information about: {', '.join(self.about)}"
        return "not checked automatically"


class Site(CamelModel):
    facility: str
    city: str
    country: str
    km: float


class Route(CamelModel):
    """How the trial became a candidate."""

    hops: int | None = None
    via: tuple[str, ...] = ()
    vector_rank: int | None = None
    text_rank: int | None = None


class TrialMatch(CamelModel):
    nct: str
    title: str
    phase: str | None
    sponsor: str | None
    conditions: tuple[str, ...]
    interventions: tuple[str, ...]
    verdict: Verdict
    score: float
    route: Route
    met: int
    violated: int
    unknown: int
    criteria_count: int
    # The criteria that decided the verdict; for NEAR_MISS the single one that is violated.
    blocking: tuple[CriterionCheck, ...]
    supporting: tuple[CriterionCheck, ...]
    sites: tuple[Site, ...] = ()
    # Every criterion, only when a trial is explained.
    criteria: tuple[CriterionCheck, ...] = ()


class MatchResult(CamelModel):
    patient: str
    candidates: int
    checked: int
    eligible: int
    near_miss: int
    excluded: int
    seconds: float
    matches: tuple[TrialMatch, ...]


def patient_params(patient: Patient) -> dict[str, Any]:
    """The ``$patient`` map that every match query takes."""
    condition_ids = [condition.mesh_id for condition in patient.conditions]
    concept_ids = [f"bio:{key}:{status}" for key, status in patient.biomarkers.items()]
    concept_ids += [*patient.prior_therapies, *patient.other]
    status = patient.biomarkers.get
    if status("ER") == "negative" and status("PR") == "negative":
        concept_ids.append("bio:HR:negative")
        if status("HER2") == "negative" and BREAST_NEOPLASMS in condition_ids:
            condition_ids.append(TRIPLE_NEGATIVE)
    measures = dict(patient.labs)
    if patient.ecog is not None:
        measures["ECOG"] = patient.ecog
    return {
        "age": patient.age,
        "sex": patient.sex,
        "latitude": patient.location.latitude,
        "longitude": patient.location.longitude,
        "conditionMeshIds": list(dict.fromkeys(condition_ids)),
        "conceptIds": list(dict.fromkeys(concept_ids)),
        "measures": measures,
    }


def search_text(patient: Patient) -> str:
    """Search words for the full-text index: plain lower-case words, no query operators."""
    text = " ".join([patient.summary, *(condition.name for condition in patient.conditions)])
    words = [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOP_WORDS]
    return " ".join(dict.fromkeys(words))


def verdict_for(checks: list[CriterionCheck]) -> tuple[Verdict, list[CriterionCheck]]:
    """The verdict and the criteria behind it.

    Several atomic criteria can come from one bullet of the trial's text; a bullet counts
    once, so "exactly one violated" means one sentence the patient would have to change.
    """
    violated: dict[str, CriterionCheck] = {}
    for check in checks:
        if check.state == "VIOLATED":
            violated.setdefault(check.text, check)
    if not violated:
        return "ELIGIBLE", []
    return ("NEAR_MISS" if len(violated) == 1 else "EXCLUDED"), list(violated.values())


class Matcher:
    """Runs the match queries on one open store."""

    def __init__(self, conn: relate.Connection, queries_dir: Path = QUERIES_DIR) -> None:
        self._conn = conn
        self._queries_dir = queries_dir

    def _run(self, name: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        cursor = self._conn.execute(statement(name, self._queries_dir), params)
        return [dict(row) for row in cursor]

    def match(
        self,
        patient: Patient,
        embedding: list[float] | None = None,
        *,
        limit: int = LIMIT,
        pool: int = POOL,
    ) -> MatchResult:
        """Rank the trials for a patient. Without an embedding only the graph route runs."""
        started = time.perf_counter()
        params = patient_params(patient)

        routes: dict[str, Route] = {}
        for row in self._run("match_candidates", {"patient": params, "limit": 5000}):
            routes[row["nct"]] = Route(hops=row["hops"], via=tuple(row["via"]))
        retrieval: dict[str, float] = {}
        if embedding is not None:
            hybrid = self._run(
                "match_hybrid",
                {
                    "patient": params,
                    "embedding": embedding,
                    "text": search_text(patient),
                    "k": 400,
                    "limit": 400,
                },
            )
            top = max((row["score"] for row in hybrid), default=1.0)
            for row in hybrid:
                retrieval[row["nct"]] = row["score"] / top
                found = routes.get(row["nct"], Route())
                routes[row["nct"]] = found.model_copy(
                    update={"vector_rank": row["vectorRank"], "text_rank": row["textRank"]}
                )

        def proximity(nct: str) -> float:
            hops = routes[nct].hops
            return 0.0 if hops is None else 1 / (1 + hops)

        ordered = sorted(routes, key=lambda n: (-(proximity(n) + retrieval.get(n, 0.0)), n))
        checked = ordered[:pool]

        by_trial: dict[str, list[CriterionCheck]] = {nct: [] for nct in checked}
        for row in self._run("check_criteria", {"ncts": checked, "patient": params}):
            by_trial[row.pop("nct")].append(CriterionCheck.model_validate(row))
        cards = {row["nct"]: row for row in self._run("trial_cards", {"ncts": checked})}

        matches = []
        for nct in checked:
            checks = by_trial[nct]
            verdict, blocking = verdict_for(checks)
            met = [check for check in checks if check.state == "MET"]
            card = cards[nct]
            total = max(card["criteriaCount"] or len(checks), 1)
            matches.append(
                TrialMatch(
                    nct=nct,
                    title=card["title"],
                    phase=card["phase"],
                    sponsor=card["sponsor"],
                    conditions=tuple(card["conditions"] or ()),
                    interventions=tuple(card["interventions"] or ()),
                    verdict=verdict,
                    score=round(proximity(nct) + retrieval.get(nct, 0.0) + len(met) / total, 4),
                    route=routes[nct],
                    met=len(met),
                    violated=sum(check.state == "VIOLATED" for check in checks),
                    unknown=sum(check.state == "UNKNOWN" for check in checks),
                    criteria_count=len(checks),
                    blocking=tuple(blocking),
                    supporting=tuple(met[:5]),
                )
            )
        matches.sort(key=lambda m: (_VERDICT_ORDER[m.verdict], -m.score, m.nct))

        shown = matches[:limit]
        sites = {
            row["nct"]: tuple(Site.model_validate(site) for site in row["sites"])
            for row in self._run(
                "nearest_sites", {"ncts": [m.nct for m in shown], "patient": params}
            )
        }
        shown = [m.model_copy(update={"sites": sites.get(m.nct, ())}) for m in shown]
        return MatchResult(
            patient=patient.id,
            candidates=len(routes),
            checked=len(checked),
            eligible=sum(m.verdict == "ELIGIBLE" for m in matches),
            near_miss=sum(m.verdict == "NEAR_MISS" for m in matches),
            excluded=sum(m.verdict == "EXCLUDED" for m in matches),
            seconds=round(time.perf_counter() - started, 3),
            matches=tuple(shown),
        )

    def explain(self, patient: Patient, nct: str) -> TrialMatch | None:
        """One trial in full: every criterion, with the graph path behind each judgement."""
        params = patient_params(patient)
        cards = self._run("trial_cards", {"ncts": [nct]})
        if not cards:
            return None
        paths: dict[str, dict[str, Any]] = {}
        for row in self._run("explain_paths", {"nct": nct, "patient": params}):
            paths.setdefault(row["id"], row)  # the shortest path comes first
        checks = []
        for row in self._run("check_criteria", {"ncts": [nct], "patient": params}):
            row.pop("nct")
            path = paths.get(row["id"], {})
            checks.append(
                CriterionCheck.model_validate(
                    {**row, "path": path.get("names", ()), "pathRels": path.get("rels", ())}
                )
            )
        candidates = self._run("match_candidates", {"patient": params, "limit": 5000})
        route = next(
            (Route(hops=r["hops"], via=tuple(r["via"])) for r in candidates if r["nct"] == nct),
            Route(),
        )
        verdict, blocking = verdict_for(checks)
        met = [check for check in checks if check.state == "MET"]
        sites = self._run("nearest_sites", {"ncts": [nct], "patient": params})
        card = cards[0]
        return TrialMatch(
            nct=nct,
            title=card["title"],
            phase=card["phase"],
            sponsor=card["sponsor"],
            conditions=tuple(card["conditions"] or ()),
            interventions=tuple(card["interventions"] or ()),
            verdict=verdict,
            score=0.0,
            route=route,
            met=len(met),
            violated=sum(check.state == "VIOLATED" for check in checks),
            unknown=sum(check.state == "UNKNOWN" for check in checks),
            criteria_count=len(checks),
            blocking=tuple(blocking),
            supporting=tuple(met[:5]),
            sites=tuple(Site.model_validate(s) for s in sites[0]["sites"]) if sites else (),
            criteria=tuple(checks),
        )


def load_patient(path: Path) -> Patient:
    return Patient.model_validate(read_json(path))


def patient_embedding(
    patient: Patient, cache_path: Path, embedder: Embedder | None = None
) -> list[float]:
    """The search vector for a patient's summary.

    Vectors for the demo patients are committed next to them, so the demo starts without
    loading the model. Any other patient is embedded on first use and cached.
    """
    text = search_text(patient)
    key = hashlib.sha256(text.encode()).hexdigest()[:16]
    cache: dict[str, Any] = read_json(cache_path) if cache_path.exists() else {}
    entry = cache.get(patient.id)
    if entry and entry["key"] == key:
        vector: list[float] = entry["vector"]
        return vector
    fresh = (embedder or MiniLMEmbedder()).encode([text])[0]
    cache[patient.id] = {"key": key, "vector": [round(float(value), 5) for value in fresh]}
    write_json(cache_path, cache)
    return [float(value) for value in fresh]


_BADGE = {
    "ELIGIBLE": "[bold green]ELIGIBLE[/]",
    "NEAR_MISS": "[bold yellow]NEAR MISS[/]",
    "EXCLUDED": "[bold red]EXCLUDED[/]",
}
_STATE = {"MET": "[green]MET[/]", "VIOLATED": "[red]VIOLATED[/]", "UNKNOWN": "[dim]UNKNOWN[/]"}


def _clip(text: str, width: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= width else text[: width - 1] + "…"


def print_result(console: Console, patient: Patient, result: MatchResult) -> None:
    console.print(f"\n[bold]{patient.label}[/]  [dim]{patient.location.label}[/]")
    console.print(f"[dim]{patient.summary}[/]")
    console.print(
        f"{result.candidates} candidates, {result.checked} checked in {result.seconds:.2f} s: "
        f"[green]{result.eligible} eligible[/], [yellow]{result.near_miss} near miss[/], "
        f"[red]{result.excluded} excluded[/]"
    )
    table = Table(show_lines=False, expand=True)
    for column in ("#", "Verdict", "Trial", "Why", "Nearest site"):
        table.add_column(column, overflow="fold")
    for rank, match in enumerate(result.matches, start=1):
        if match.verdict == "ELIGIBLE":
            why = f"{match.met} met, 0 violated, {match.unknown} to confirm"
        elif match.verdict == "NEAR_MISS":
            block = match.blocking[0]
            why = f"would qualify but for: “{_clip(block.text, 110)}” ({block.reason})"
        else:
            why = "; ".join(f"“{_clip(b.text, 50)}”" for b in match.blocking[:2])
        site = match.sites[0] if match.sites else None
        where = f"{site.city}, {site.country}\n{site.km:,.0f} km" if site else "no site listed"
        table.add_row(
            str(rank),
            _BADGE[match.verdict],
            f"{match.nct}  [dim]{match.phase or ''}[/]\n{_clip(match.title, 70)}",
            why,
            where,
        )
    console.print(table)


def print_explanation(console: Console, patient: Patient, match: TrialMatch) -> None:
    console.print(f"\n[bold]{match.nct}[/]  {match.title}")
    console.print(f"{_BADGE[match.verdict]} for {patient.label}")
    if match.route.via:
        console.print(f"Found through: {' → '.join(match.route.via)} ← STUDIES ← {match.nct}")
    for site in match.sites:
        console.print(f"  site: {site.facility}, {site.city}, {site.country} ({site.km:,.0f} km)")
    table = Table(show_lines=True, expand=True)
    for column in ("State", "Kind", "Criterion (exact text)", "Evidence"):
        table.add_column(column, overflow="fold")
    order = {"VIOLATED": 0, "MET": 1, "UNKNOWN": 2}
    for check in sorted(match.criteria, key=lambda c: (order[c.state], c.id)):
        evidence = check.reason
        if check.path:
            evidence += "\n" + " → ".join(check.path)
        if check.state == "UNKNOWN" and (check.window or check.hedge) and check.because:
            evidence += f"\nnot decided: the text says “{check.window or check.hedge}”"
        table.add_row(_STATE[check.state], check.kind.lower(), check.text, evidence)
    console.print(table)


app = typer.Typer(add_completion=False, help="TrialPath: explainable clinical-trial matching.")


@app.callback()
def _root() -> None:
    """TrialPath: explainable clinical-trial matching on an embedded Relate graph."""


@app.command()
def match(
    patients: Annotated[list[Path], typer.Argument(help="Patient JSON files.")],
    explain: Annotated[
        str | None, typer.Option("--explain", help="Show every criterion of this NCT number.")
    ] = None,
    limit: Annotated[int, typer.Option("--limit", help="Trials to list per patient.")] = 10,
    as_json: Annotated[bool, typer.Option("--json", help="Print JSON, for agents.")] = False,
) -> None:
    """Rank the recruiting trials for each patient, with the reason for every verdict."""
    settings: Settings = get_settings()
    if not settings.graph_path.exists():
        typer.echo(f"{settings.graph_path} not found. Run `make graph` first.", err=True)
        raise typer.Exit(code=1)
    console = Console()
    conn = relate.connect(str(settings.graph_path), read_only=True)
    try:
        matcher = Matcher(conn, settings.queries_dir)
        output = []
        for path in patients:
            patient = load_patient(path)
            if explain:
                explained = matcher.explain(patient, explain)
                if explained is None:
                    typer.echo(f"{explain} is not in the graph.", err=True)
                    raise typer.Exit(code=1)
                output.append(explained.to_json())
                if not as_json:
                    print_explanation(console, patient, explained)
                continue
            vector = patient_embedding(patient, settings.patient_vectors_path)
            result = matcher.match(patient, vector, limit=limit)
            output.append(result.to_json())
            if not as_json:
                print_result(console, patient, result)
        if as_json:
            typer.echo(json.dumps(output if len(output) > 1 else output[0], indent=2))
    finally:
        conn.close()


if __name__ == "__main__":
    app()
