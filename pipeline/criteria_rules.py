"""Turn a trial's free-text eligibility into atomic criteria, with rules only.

Each bullet of the text becomes one or more criteria:

* a number rule reads thresholds such as ``ECOG 0-1`` or ``ANC >= 1.5 x 10^9/L``;
* the lexicon finds the concepts the bullet is about (a biomarker status, a drug, a disease).

Every criterion keeps the bullet it came from, word for word, as its ``text``. Bullets that
no rule understands are kept too, unlinked, so nothing is silently dropped.

What the rules cannot judge is marked instead of guessed: a time window ("within 4 weeks")
or a hedge ("active", "uncontrolled", "unless") means a patient having the concept does not
by itself break the criterion.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Literal

from pipeline.jsonio import CamelModel
from pipeline.lexicon import Lexicon, Mention

PARSER = "rules-v1"
# The hedge given to a biomarker requirement that belongs to one of several cohorts.
COHORT = "cohort"

Kind = Literal["INCLUSION", "EXCLUSION"]


class Criterion(CamelModel):
    """One atomic eligibility criterion."""

    id: str
    kind: Kind
    category: str
    text: str
    concepts: tuple[str, ...] = ()
    negated: bool = False
    measure: str | None = None
    operator: str | None = None
    value: float | None = None
    unit: str | None = None
    window: str | None = None
    hedge: str | None = None


class TrialCriteria(CamelModel):
    """All criteria of one trial, as stored in ``data/criteria/*.jsonl``."""

    nct: str
    parser: str
    criteria: tuple[Criterion, ...]


_HEADER = re.compile(
    r"^\W*(?:\d+(?:\.\d+)*\W+)?[\w ,/&()-]{0,45}\b(inclusion|exclusion)s?\b[\w ,/&()-]{0,45}:?\W*$",
    re.IGNORECASE,
)
_BULLET = re.compile(
    r"^\s*(?:[*•·▪■○●-]|\d{1,2}(?:\.\d{1,2})*[.)]?|\(\d{1,2}\)|[a-zA-Z][.)]|"
    r"\([a-zA-Z]\)|[ivxIVX]{1,4}[.)])\s+"
)
_NONE_OF = re.compile(
    r"none of the following|not have any of the following|must not have|must not meet|"
    r"absence of (?:any of )?the following",
    re.IGNORECASE,
)

_WINDOW = re.compile(
    r"within\s+(?:the\s+)?(?:last|past|previous|prior)?\s*\d+\s*\w+"
    r"(?:\s+(?:of|before|prior to|after|from|preceding))?"
    r"|(?:in|during|for|over)\s+the\s+(?:last|past|previous|preceding)\s+\d+\s*\w+"
    r"|\d+\s*(?:days?|weeks?|months?|years?)\s+(?:prior|before|of|preceding|from|after)"
    r"|(?:<|<=|>|>=|less than|more than|at least)\s*\d+\s*(?:days?|weeks?|months?|years?)"
    r"|\b(?:prior to|before)\s+(?:randomi[sz]ation|enrol+ment|the first dose|first dose|"
    r"study entry|study treatment|screening|registration|cycle 1|c1d1|day 1)",
    re.IGNORECASE,
)
_HEDGE = re.compile(
    r"\b(active|uncontrolled|symptomatic|untreated|unstable|severe|significant|serious|"
    r"poorly controlled|requiring|requires|progressive|progressing|suspected|unless|except|"
    r"exception|other than|allowed|permitted|eligible|may be|can be|acceptable|not required|"
    r"stable|toxicit\w*|adverse|recover\w*|resolv\w*|concurrent\w*|concomitant\w*|planned|"
    r"ongoing|current\w*|investigational|if\b|provided|only|maximum|more than|at least|"
    r"lines?|regimens?|adjuvant|neoadjuvant|maintenance|candidate|refus\w*|intoleran\w*|"
    r"ineligible|contraindicat\w*|hypersensitiv\w*|allerg\w*|risk|exempt\w*|note|"
    r"toxic\w*|exclud\w*|caused by|due to|related to|induced|arms?|cohorts?|sub-?study|"
    r"part [a-z0-9]|group [a-z0-9])\b",
    re.IGNORECASE,
)

_NUMBER = r"(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
_OPERATOR = r"(>=|<=|>|<|=)"
_WORD_OPERATORS = (
    (
        r"(?:greater than or equal to|equal to or greater than|at least|no less than|"
        r"not less than|≥|⩾|≧)",
        ">=",
    ),
    (
        r"(?:less than or equal to|equal to or less than|no more than|not more than|"
        r"at most|not exceeding|≤|⩽|≦)",
        "<=",
    ),
    (r"(?:greater than|more than|above|over|＞)", ">"),
    (r"(?:less than|lower than|below|under|＜)", "<"),
)

# measure, what the patient reports it in, keyword, and how to bring a value to that unit.
_LABS: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("ANC", "10^9/L", re.compile(r"absolute neutrophil count|\banc\b|neutrophils?(?: count)?")),
    ("platelets", "10^9/L", re.compile(r"platelets?(?: count)?|\bplt\b")),
    ("hemoglobin", "g/dL", re.compile(r"ha?emoglobin|\bhgb\b|\bhb\b")),
    (
        "creatinineClearance",
        "mL/min",
        re.compile(r"creatinine clearance|\bcrcl\b|\bccr\b|glomerular filtration rate|\begfr\b"),
    ),
    ("bilirubinXULN", "x ULN", re.compile(r"bilirubin")),
    (
        "astAltXULN",
        "x ULN",
        re.compile(
            r"\bast\b|\balt\b|\bsgot\b|\bsgpt\b|aspartate aminotransferase|"
            r"alanine aminotransferase|transaminases?"
        ),
    ),
    ("creatinineXULN", "x ULN", re.compile(r"creatinine(?! clearance)")),
    ("LVEF", "%", re.compile(r"\blvef\b|left ventricular ejection fraction")),
)
_ECOG = re.compile(r"\becog\b|eastern cooperative oncology group|zubrod|who performance|\bps\b")
_KARNOFSKY = re.compile(r"karnofsky|\bkps\b")


def _unescape(text: str) -> str:
    """ClinicalTrials.gov escapes some characters as Markdown: ``\\>`` means ``>``."""
    return re.sub(r"\\([<>*_\[\]~#+.()-])", r"\1", text)


def _normalise(text: str) -> str:
    """Lower-cased text with comparison words turned into symbols, for the number rules."""
    out = _unescape(text).lower()
    for pattern, symbol in _WORD_OPERATORS:
        out = re.sub(pattern, f" {symbol} ", out)
    out = re.sub(r"=\s*>|≥", ">=", out)
    out = re.sub(r"=\s*<|≤", "<=", out)
    return re.sub(r"[ \t]+", " ", out)


def _number(text: str) -> float:
    return float(text.replace(",", ""))


def _threshold(window: str) -> tuple[str, float, str] | None:
    """The first ``operator number`` in the text after a keyword, with what follows it."""
    match = re.search(rf"{_OPERATOR}\s*{_NUMBER}", window)
    if not match:
        return None
    return match.group(1), _number(match.group(2)), window[match.end() : match.end() + 30]


def _numeric(text: str) -> list[tuple[str, str, float, str, str]]:
    """``(measure, operator, value, unit, category)`` for every threshold the text states."""
    found: list[tuple[str, str, float, str, str]] = []
    norm = _normalise(text)
    has_egfr_filtration = bool(re.search(r"\beGFR\b", _unescape(text)))

    ecog = _ECOG.search(norm)
    if ecog and not (ecog.group() == "ps" and "performance" not in norm):
        window = re.split(r"[.;]|\bor\s+k|karnofsky|\bkps\b", norm[ecog.end() : ecog.end() + 70])[0]
        threshold = _threshold(window)
        digits = [int(d) for d in re.findall(r"(?<![\d.>])\b([0-4])\b(?![\d.%])", window)]
        if threshold and threshold[1] <= 4:
            found.append(("ECOG", threshold[0], threshold[1], "", "performance_status"))
        elif digits:
            found.append(("ECOG", "<=", float(max(digits)), "", "performance_status"))

    karnofsky = _KARNOFSKY.search(norm)
    if karnofsky:
        threshold = _threshold(norm[karnofsky.end() : karnofsky.end() + 50])
        if threshold and 10 <= threshold[1] <= 100:
            found.append(("KPS", threshold[0], threshold[1], "%", "performance_status"))

    for measure, unit, keyword in _LABS:
        match = keyword.search(norm)
        if not match:
            continue
        if measure == "creatinineClearance" and match.group() == "egfr" and not has_egfr_filtration:
            continue  # EGFR the gene, not the filtration rate
        window = re.split(r";", norm[match.end() : match.end() + 60])[0]
        threshold = _threshold(window)
        if not threshold:
            continue
        operator, value, rest = threshold
        relative = bool(
            re.match(
                r"\s*(?:x|×|times)?\s*(?:the\s+)?(?:institutional\s+)?"
                r"(?:uln|upper limit)",
                rest,
            )
        )
        if unit == "x ULN":
            if not relative:
                continue
        elif relative:
            continue
        elif measure in {"ANC", "platelets"} and value >= 500:
            value /= 1000  # cells per microlitre to 10^9 per litre
        elif measure == "hemoglobin":
            if "mmol" in rest:
                continue
            if value >= 30:
                value /= 10  # g/L to g/dL
        found.append((measure, operator, round(value, 3), unit, "lab"))
    return found


# "... for metastatic disease", "... in the metastatic setting": what a therapy was for.
_PURPOSE = re.compile(r"\b(?:for|in)\s+(?:\w+\s+){0,3}$", re.IGNORECASE)

# Measures where a higher value is the healthy side. For the rest, lower is healthier.
_HIGHER_IS_BETTER = {"ANC", "platelets", "hemoglobin", "creatinineClearance", "LVEF", "KPS"}
_FLIPPED = {"<": ">=", "<=": ">", ">": "<=", ">=": "<"}


def _as_requirement(measure: str, operator: str) -> str:
    """The operator of the threshold the patient has to pass.

    "ANC >= 1.5" (a requirement) and "ANC < 1.5" (a reason to exclude) say the same thing,
    and trials write either one under either heading. Which side is the healthy one is
    known for every measure, so each threshold is stored as the requirement.
    """
    wants_high = operator in {">", ">="}
    if operator == "=" or wants_high == (measure in _HIGHER_IS_BETTER):
        return operator
    return _FLIPPED[operator]


def split_criteria(text: str) -> list[tuple[Kind, str, bool]]:
    """The bullets of an eligibility text as ``(kind, bullet, denied by its parent line)``.

    A bullet is one line without its marker, so it is an exact piece of the text.
    """
    lines = text.splitlines()
    has_header = any(_HEADER.match(line) and len(line) < 100 for line in lines)
    kind: Kind | None = None if has_header else "INCLUSION"
    items: list[tuple[Kind, str, bool]] = []
    deny_below: int | None = None
    for line in lines:
        if not line.strip():
            continue
        if len(line) < 100 and (header := _HEADER.match(line)):
            words = line.lower()
            excluded = header.group(1).lower() == "exclusion" or "non inclusion" in words
            kind = "EXCLUSION" if excluded or "non-inclusion" in words else "INCLUSION"
            deny_below = None
            continue
        if kind is None:
            continue
        indent = len(line) - len(line.lstrip())
        if deny_below is not None and indent <= deny_below:
            deny_below = None
        bullet = _BULLET.sub("", line, count=1).strip()
        if sum(character.isalpha() for character in bullet) < 3:
            continue
        items.append((kind, bullet, deny_below is not None))
        if kind == "INCLUSION" and bullet.endswith(":") and _NONE_OF.search(bullet):
            deny_below = indent
    return items


def _category(concept_ids: Iterable[str], kind: Kind, lexicon: Lexicon) -> str:
    kinds = {lexicon.concepts[concept_id].kind for concept_id in concept_ids}
    if "biomarker" in kinds:
        return "biomarker"
    if kinds & {"drug", "therapy"}:
        return "prior_therapy"
    if "status" in kinds:
        return "pregnancy"
    if "condition" in kinds:
        return "condition" if kind == "INCLUSION" else "comorbidity"
    return "other"


def _groups(mentions: list[Mention], text: str) -> list[tuple[tuple[str, ...], bool]]:
    """Concepts that belong to one criterion, as ``(concept ids, negated)``.

    Each biomarker is its own criterion, because "HR-positive, HER2-negative" needs both.
    Two biomarkers joined by "or" or "/" with the same status ("ER/PR positive") stay
    together. Everything else is grouped by whether the text denies it.
    """
    groups: list[tuple[list[str], bool]] = []
    previous: Mention | None = None
    for mention in mentions:
        if not mention.biomarker:
            continue
        same_marker = previous is not None and previous.biomarker == mention.biomarker
        joined = (
            previous is not None
            and previous.negated == mention.negated
            and previous.concept_id.rsplit(":", 1)[1] == mention.concept_id.rsplit(":", 1)[1]
            and re.fullmatch(r"\s*(?:/|or|and/or)\s*", text[previous.end : mention.start])
        )
        if groups and previous is not None and (same_marker or joined):
            if mention.concept_id not in groups[-1][0]:
                groups[-1][0].append(mention.concept_id)
        else:
            groups.append(([mention.concept_id], mention.negated))
        previous = mention
    for negated in (False, True):
        ids = [m.concept_id for m in mentions if not m.biomarker and m.negated == negated]
        if ids:
            groups.append((list(dict.fromkeys(ids)), negated))
    return [(tuple(ids), negated) for ids, negated in groups]


def parse_trial(
    nct: str, text: str, lexicon: Lexicon, own_conditions: Iterable[str] = ()
) -> TrialCriteria:
    """All atomic criteria of one trial.

    ``own_conditions`` are the MeSH IDs of what the trial studies, with their ancestors. An
    exclusion that names the studied disease ("metastatic breast cancer" in a breast cancer
    trial) narrows the disease; it does not exclude everyone who has it, so it is not linked.
    """
    own = {f"mesh:{mesh_id}" for mesh_id in own_conditions}
    criteria: list[Criterion] = []

    def add(kind: Kind, bullet: str, **fields: object) -> None:
        criteria.append(
            Criterion(id=f"{nct}:{len(criteria) + 1:03d}", kind=kind, text=bullet, **fields)
        )

    for kind, bullet, denied in split_criteria(text):
        clean = _unescape(bullet)
        window = _WINDOW.search(clean)
        hedge = _HEDGE.search(clean)
        marks = {
            "window": window.group().strip() if window else None,
            "hedge": hedge.group().lower() if hedge else None,
        }
        numbers = _numeric(bullet)
        for measure, operator, value, unit, category in numbers:
            add(kind, bullet, category=category, measure=measure,
                operator=_as_requirement(measure, operator), value=value,
                unit=unit or None)  # fmt: skip
        mentions = [
            mention
            for mention in lexicon.tag(clean)
            if not (mention.concept_id in own and (kind == "EXCLUSION" or mention.negated))
        ]
        # In an exclusion, "metastatic" next to something else qualifies that other thing
        # ("metastatic lung cancer", "therapy for metastatic disease"). Only by itself does
        # it exclude patients whose cancer has spread.
        if kind == "EXCLUSION" and any(m.concept_id != "cond:metastatic" for m in mentions):
            mentions = [m for m in mentions if m.concept_id != "cond:metastatic"]
        mentions = [
            m
            for m in mentions
            if not (m.concept_id == "cond:metastatic" and _PURPOSE.search(clean[: m.start]))
        ]
        groups = _groups(mentions, clean)
        for concept_ids, negated in groups:
            add(kind, bullet, category=_category(concept_ids, kind, lexicon),
                concepts=concept_ids, negated=negated != denied, **marks)  # fmt: skip
        if not numbers and not groups:
            add(kind, bullet, category="other", **marks)
    return TrialCriteria(nct=nct, parser=PARSER, criteria=tuple(_mark_cohorts(criteria)))


def _mark_cohorts(criteria: list[Criterion]) -> list[Criterion]:
    """Mark biomarker requirements that cannot all apply to one patient.

    A trial that asks for "HER2-positive" in one inclusion bullet and "HER2-negative" in
    another has several cohorts. Which one a patient belongs to is not in the text the
    rules read, so neither requirement may count as violated.
    """
    required: dict[str, list[set[str]]] = {}
    for item in criteria:
        if item.kind == "INCLUSION" and item.category == "biomarker" and not item.negated:
            marker = item.concepts[0].split(":")[1]
            required.setdefault(marker, []).append(set(item.concepts))
    conflicted = {
        marker
        for marker, asked in required.items()
        if any(not (first & second) for first in asked for second in asked)
    }
    return [
        item.model_copy(update={"hedge": COHORT})
        if item.category == "biomarker"
        and item.kind == "INCLUSION"
        and item.concepts[0].split(":")[1] in conflicted
        else item
        for item in criteria
    ]
