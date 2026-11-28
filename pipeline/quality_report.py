"""Write ``docs/PARSING_QUALITY.md``: what the criteria parser produced, and a sample to check.

Run it with ``python -m pipeline.quality_report`` after ``make parse``.
"""

from __future__ import annotations

import hashlib
from collections import Counter

from pipeline.config import REPO_ROOT, Settings, get_settings
from pipeline.criteria_rules import COHORT, Criterion, TrialCriteria
from pipeline.jsonio import read_json
from pipeline.parse_criteria import load_lexicon, read_criteria, stats

SAMPLE_SIZE = 30
SAMPLE_SEED = "trialpath-2026"
REPORT = REPO_ROOT / "docs" / "PARSING_QUALITY.md"
# The check of the sample, by bullet key: "ok" or what is wrong. Kept in a file so
# that regenerating the report does not lose it.
REVIEW = REPO_ROOT / "docs" / "parsing_review.json"


def _cell(text: str) -> str:
    return " ".join(text.replace("|", "\\|").split())


def _reading(criterion: Criterion, names: dict[str, str]) -> str:
    if criterion.measure:
        unit = f" {criterion.unit}" if criterion.unit else ""
        return f"number: {criterion.measure} {criterion.operator} {criterion.value:g}{unit}"
    if not criterion.concepts:
        return "not linked"
    concepts = ", ".join(names.get(c, c) for c in criterion.concepts)
    marks = []
    if criterion.negated:
        marks.append("denied")
    if criterion.window:
        marks.append(f"window “{criterion.window}”")
    if criterion.hedge:
        marks.append(f"hedge “{criterion.hedge}”")
    return concepts + (f" ({'; '.join(marks)})" if marks else "")


def _sample(trials: list[TrialCriteria]) -> list[tuple[str, list[Criterion]]]:
    """``SAMPLE_SIZE`` bullets, each with all the criteria read from it.

    Bullets are picked by a hash of the trial and the text, so the same ones come out on
    every run, also after the parser has changed how it reads them.
    """
    bullets: dict[str, list[Criterion]] = {}
    for trial in trials:
        for criterion in trial.criteria:
            raw = f"{SAMPLE_SEED}|{trial.nct}|{criterion.text}".encode()
            bullets.setdefault(hashlib.sha256(raw).hexdigest()[:12], []).append(criterion)
    return [(key, bullets[key]) for key in sorted(bullets)[:SAMPLE_SIZE]]


def build_report(settings: Settings) -> str:
    lexicon, _ = load_lexicon(settings)
    names = {concept_id: concept.name for concept_id, concept in lexicon.concepts.items()}
    trials = list(read_criteria(settings))
    summary = stats(trials)
    criteria = [criterion for trial in trials for criterion in trial.criteria]

    certainty: Counter[str] = Counter()
    for criterion in criteria:
        if criterion.measure:
            certainty["a number threshold"] += 1
        elif not criterion.concepts:
            certainty["not linked (shown to the user, never judged)"] += 1
        elif criterion.hedge == COHORT:
            certainty["linked, one of several cohorts (never VIOLATED)"] += 1
        elif criterion.window or criterion.hedge:
            certainty["linked, with a time window or hedge (having it is not VIOLATED)"] += 1
        else:
            certainty["linked, plain statement"] += 1

    sample = _sample(trials)
    review: dict[str, str] = read_json(REVIEW) if REVIEW.exists() else {}
    reviewed = [review[key] for key, _ in sample if key in review]
    correct = sum(note.startswith("ok") for note in reviewed)

    total = summary.criteria
    shares = [
        f"| {name} | {count:,} | {count / total:.1%} |" for name, count in certainty.most_common()
    ]
    lines = [
        "# Parsing quality",
        "",
        f"Parser: `{trials[0].parser}` (rules and dictionary matching; no LLM, no key).",
        "Regenerate with `make parse && uv run python -m pipeline.quality_report`.",
        "",
        "## Coverage",
        "",
        "| | Count | Share |",
        "|---|---:|---:|",
        f"| Trials in the snapshot | {summary.trials:,} | |",
        f"| Trials with at least one criterion | {summary.trials_with_criteria:,} | "
        f"{summary.trials_with_criteria / summary.trials:.1%} |",
        f"| Atomic criteria | {total:,} | |",
        f"| Linked to a concept | {summary.linked:,} | {summary.linked / total:.1%} |",
        f"| Number thresholds | {summary.numeric:,} | {summary.numeric / total:.1%} |",
        f"| Can be judged (linked or a threshold) | {summary.linked + summary.numeric:,} | "
        f"{(summary.linked + summary.numeric) / total:.1%} |",
        "",
        "## By kind and category",
        "",
        "| | Count |",
        "|---|---:|",
        *(f"| {name} | {count:,} |" for name, count in summary.by_kind.items()),
        *(f"| {name} | {count:,} |" for name, count in summary.by_category.items()),
        "",
        "## How sure the parser is",
        "",
        "The matcher only calls a criterion VIOLATED on a plain statement or a number.",
        "",
        "| | Count | Share |",
        "|---|---:|---:|",
        *shares,
        "",
        f"## Spot check: {SAMPLE_SIZE} random bullets",
        "",
        "Picked by a hash of the trial and the text, so the same bullets come out on every",
        "run. “Reading” is everything the parser stored for the bullet. “Check” was filled",
        "in by the AI assistant that built this project (Claude), reading each row against",
        "its text. It is not a clinician's review.",
        "",
    ]
    if reviewed:
        fixed = sum("after a fix" in note for note in reviewed)
        lines += [
            f"Result: {correct} of {len(reviewed)} checked bullets are read correctly"
            + (
                f", {fixed} of them only after a fix that this check led to "
                f"({correct - fixed} of {len(reviewed)} before)."
                if fixed
                else "."
            ),
            "",
        ]
    lines += [
        "| # | Trial | Kind | Text (exact) | Reading | Check |",
        "|---:|---|---|---|---|---|",
    ]
    for number, (key, found) in enumerate(sample, start=1):
        first = found[0]
        reading = " + ".join(_reading(criterion, names) for criterion in found)
        lines.append(
            f"| {number} | `{first.id.split(':')[0]}` | {first.kind.lower()} | "
            f"{_cell(first.text[:300])} | {_cell(reading)} | {_cell(review.get(key, ''))} |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    REPORT.write_text(build_report(get_settings()), encoding="utf-8")
    print(f"Wrote {REPORT}")


if __name__ == "__main__":
    main()
