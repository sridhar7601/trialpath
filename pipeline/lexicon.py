"""The vocabulary of clinical concepts, and a tagger that finds them in text.

Three sources make up the vocabulary:

* MeSH disease descriptors (branch C) with their entry terms, so "breast cancer" and
  "mammary carcinoma" both mean Breast Neoplasms;
* ``data/biomarkers.csv``: HER2, EGFR, ALK and so on, each with the statuses it can have;
* ``data/concepts.csv``: cancer drugs with their classes, kinds of therapy, and a few
  conditions and states that MeSH does not name the way trials do.

The tagger is plain dictionary matching plus rules for biomarker status and negation. It
needs no model and no key, and the same text always gives the same result.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from pipeline.fetch_mesh import Descriptor
from pipeline.jsonio import CamelModel

MAX_TERM_TOKENS = 8

# MeSH descriptors that are too general to say anything about one patient, or that mean
# something else in eligibility text. Linking them would create false matches.
STOP_MESH = {
    "D009369": "Neoplasms",
    "D002277": "Carcinoma",
    "D000230": "Adenocarcinoma",
    "D004194": "Disease",
    "D013577": "Syndrome",
    "D009362": "Neoplasm Metastasis (the curated 'Metastatic disease' is used instead)",
    "D012008": "Recurrence",
    "D009364": "Neoplasm Recurrence, Local",
    "D018450": "Disease Progression",
    "D002908": "Chronic Disease",
    "D000208": "Acute Disease",
    "D010335": "Pathologic Processes",
    "D003643": "Death",
    "D009385": "Neoplastic Processes",
    "D020969": "Disease Attributes",
    "D011183": "Postoperative Complications",
    "D064420": "Drug-Related Side Effects and Adverse Reactions",
    "D014947": "Wounds and Injuries",
    "D009361": "Neoplasm Invasiveness",
    "D015430": "Weight Gain",
    "D015431": "Weight Loss",
    "D001835": "Body Weight",
    "D004417": "Dyspnea",
    "D005221": "Fatigue",
    "D010146": "Pain",
    "D012678": "Sensation Disorders",
    "D012816": "Signs and Symptoms",
}

# Entry terms that are everyday words in eligibility text rather than the disease.
STOP_TERMS = {
    "disease", "diseases", "cancer", "cancers", "tumor", "tumors", "malignancy", "lesion",
    "syndrome", "infection", "infections", "complication", "complications", "injury",
    "progression", "recurrence", "relapse", "metastasis", "metastases", "symptoms",
    "pathology", "disorder", "disorders", "mass", "growth", "attack", "shock", "stress",
    "fever", "nausea", "vomiting", "bleeding", "hemorrhage", "inflammation", "fracture",
    "fractures", "burns", "falls", "cold", "pressure", "weakness", "collapse", "death",
    "ulcer", "fistula", "edema", "obesity", "thinness", "cachexia", "confusion",
}  # fmt: skip

_TOKEN = re.compile(r"[a-z0-9]+")
_SPELLING = (("tumour", "tumor"), ("haem", "hem"), ("aemia", "emia"), ("oesoph", "esoph"))

_NEGATION_BEFORE = re.compile(
    r"\b(no|not|without|never|free of|free from|absence of|lack of|naive to|naïve to|"
    r"cannot have|must not|should not|neither|nor)\b[^.;:]{0,60}$",
    re.IGNORECASE,
)
_NEGATION_AFTER = re.compile(r"^[\s-]*(na[iï]ve|is not allowed|are not allowed)", re.IGNORECASE)

_STATUS_NAMES = {
    "positive": "positive",
    "negative": "negative",
    "low": "low",
    "mutated": "mutated",
    "wildtype": "wild-type",
}
_STATUSES = {
    "receptor": ("positive", "negative"),
    "gene": ("mutated", "wildtype"),
    "fusion": ("positive", "negative"),
}
# Status words, tested in this order on the text right after (or right before) a biomarker.
_STATUS_RULES: dict[str, tuple[tuple[str, re.Pattern[str]], ...]] = {
    "receptor": (
        ("negative", re.compile(r"negative|\bneg\b|non-?amplified|not amplified|\b0\b", re.I)),
        ("low", re.compile(r"\blow\b|ultralow", re.I)),
        ("positive", re.compile(r"positive|\bpos\b|overexpress|amplif|expressing|3\+", re.I)),
    ),
    "gene": (
        ("wildtype", re.compile(r"wild[\s-]?type|\bwt\b|unmutated|non-?mutated|negative", re.I)),
        (
            "mutated",
            re.compile(
                r"mutat|mutant|alteration|activating|sensiti[sz]ing|exon\s?\d+|l858r|t790m|"
                r"deletion|insertion|variant|positive|g12c|v600",
                re.I,
            ),
        ),
    ),
    "fusion": (
        ("negative", re.compile(r"negative|wild[\s-]?type", re.I)),
        ("positive", re.compile(r"rearrang|fusion|translocation|positive|alteration", re.I)),
    ),
}
_JOINER = re.compile(r"^\s*(/|,|or|and|and/or)\s*$", re.IGNORECASE)


class Concept(CamelModel):
    """One node of the concept layer: what a criterion is about, and what a patient has."""

    id: str
    name: str
    kind: str
    same_as: str | None = None
    broader: tuple[str, ...] = ()
    contradicts: tuple[str, ...] = ()


@dataclass(frozen=True)
class Mention:
    """A concept found in a text, with whether the text denies it."""

    start: int
    end: int
    concept_id: str
    negated: bool = False

    @property
    def biomarker(self) -> str | None:
        """``HER2`` for ``bio:HER2:positive``; ``None`` for anything that is not a biomarker."""
        parts = self.concept_id.split(":")
        return parts[1] if parts[0] == "bio" and len(parts) == 3 else None


@dataclass(frozen=True)
class _Biomarker:
    key: str
    name: str
    kind: str
    pattern: re.Pattern[str]
    default_status: str | None


def _stem(token: str) -> str:
    for british, american in _SPELLING:
        token = token.replace(british, american)
    if token == "metastases":
        return "metastasis"
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 3 and token.endswith("s") and not token.endswith(("ss", "us", "is")):
        return token[:-1]
    return token


def _key(term: str) -> tuple[str, ...]:
    return tuple(_stem(token) for token in _TOKEN.findall(term.lower()))


def _split(cell: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in cell.split("|") if part.strip())


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def _synonym_pattern(synonyms: Iterable[str]) -> re.Pattern[str]:
    """Match any synonym as a whole word. Short all-capital names must match in capitals."""
    parts = []
    for synonym in sorted(synonyms, key=len, reverse=True):
        escaped = re.escape(synonym).replace(r"\ ", r"[\s-]?").replace(r"\-", r"[\s-]?")
        short = len(synonym) <= 5 and synonym.isupper()
        parts.append(escaped if short else f"(?i:{escaped})")
    return re.compile(rf"(?<![A-Za-z0-9])(?:{'|'.join(parts)})(?![A-Za-z0-9])")


class Lexicon:
    """Concepts by ID, and ``tag`` to find them in a text."""

    def __init__(
        self,
        descriptors: Iterable[Descriptor],
        biomarker_rows: Iterable[dict[str, str]],
        concept_rows: Iterable[dict[str, str]],
    ) -> None:
        self.concepts: dict[str, Concept] = {}
        self._terms: dict[tuple[str, ...], str] = {}
        self._exact: dict[str, str] = {}
        self._biomarkers: list[_Biomarker] = []

        for item in descriptors:
            if item.mesh_id in STOP_MESH or not any(n.startswith("C") for n in item.tree_numbers):
                continue
            concept_id = f"mesh:{item.mesh_id}"
            self.concepts[concept_id] = Concept(
                id=concept_id, name=item.name, kind="condition", same_as=item.mesh_id
            )
            for term in (item.name, *item.synonyms):
                if "," not in term and term.lower() not in STOP_TERMS:
                    self._add_term(term, concept_id, curated=False)

        for row in biomarker_rows:
            self._add_biomarker(row)
        for row in concept_rows:
            self._add_curated(row)
        # An oestrogen- or progesterone-receptor-positive tumour is hormone-receptor positive.
        for key in ("ER", "PR"):
            concept = self.concepts.get(f"bio:{key}:positive")
            if concept and "bio:HR:positive" in self.concepts:
                self.concepts[concept.id] = concept.model_copy(
                    update={"broader": (*concept.broader, "bio:HR:positive")}
                )

    @classmethod
    def from_files(cls, descriptors: Iterable[Descriptor], data_dir: Path) -> Lexicon:
        return cls(
            descriptors,
            _read_csv(data_dir / "biomarkers.csv"),
            _read_csv(data_dir / "concepts.csv"),
        )

    def _add_term(self, term: str, concept_id: str, *, curated: bool) -> None:
        key = _key(term)
        if not key or len(key) > MAX_TERM_TOKENS:
            return
        if len(key) == 1 and len(key[0]) < 4:
            # Too short to match by itself, unless it is a curated abbreviation in capitals.
            if curated and len(term) >= 3 and term.isupper():
                self._exact[term] = concept_id
            return
        if curated or key not in self._terms:
            self._terms[key] = concept_id

    def _add_biomarker(self, row: dict[str, str]) -> None:
        key, kind = row["key"], row["type"]
        statuses = (*_STATUSES[kind], "low") if key == "HER2" else _STATUSES[kind]
        ids = {status: f"bio:{key}:{status}" for status in statuses}
        for status, concept_id in ids.items():
            parent = f"bio:{row['broader']}:{status}" if row.get("broader") else None
            self.concepts[concept_id] = Concept(
                id=concept_id,
                name=f"{row['name']} {_STATUS_NAMES[status]}",
                kind="biomarker",
                broader=(parent,) if parent else (),
                contradicts=tuple(other for other in ids.values() if other != concept_id),
            )
        # A named variant ("KRAS G12C") is a mutation unless the text says otherwise.
        self._biomarkers.append(
            _Biomarker(
                key=key,
                name=row["name"],
                kind=kind,
                pattern=_synonym_pattern(_split(row["synonyms"])),
                default_status="mutated" if row.get("broader") or key == "MET" else None,
            )
        )

    def _add_curated(self, row: dict[str, str]) -> None:
        concept_id = row["id"]
        existing = self.concepts.get(concept_id)
        self.concepts[concept_id] = Concept(
            id=concept_id,
            name=row["name"],
            kind=row["kind"],
            same_as=row["same_as"] or (existing.same_as if existing else None),
            broader=_split(row["broader"]),
            contradicts=_split(row["contradicts"]),
        )
        for term in (row["name"], *_split(row["synonyms"])):
            self._add_term(term, concept_id, curated=True)

    def tag(self, text: str) -> list[Mention]:
        """Every concept the text names, in reading order, longest name first."""
        found = self._tag_biomarkers(text)
        taken = [(m.start, m.end) for m in found]
        for start, end, concept_id in self._tag_terms(text):
            if all(end <= s or start >= e for s, e in taken):
                found.append(Mention(start, end, concept_id, self._negated(text, start, end)))
        return sorted(found, key=lambda m: (m.start, m.end))

    def _tag_terms(self, text: str) -> list[tuple[int, int, str]]:
        tokens = [(m.start(), m.end(), _stem(m.group())) for m in _TOKEN.finditer(text.lower())]
        found: list[tuple[int, int, str]] = []
        index = 0
        while index < len(tokens):
            for size in range(min(MAX_TERM_TOKENS, len(tokens) - index), 0, -1):
                key = tuple(token[2] for token in tokens[index : index + size])
                concept_id = self._terms.get(key)
                if concept_id is None and size == 1:
                    start, end = tokens[index][0], tokens[index][1]
                    concept_id = self._exact.get(text[start:end])
                if concept_id is not None:
                    found.append((tokens[index][0], tokens[index + size - 1][1], concept_id))
                    index += size - 1
                    break
            index += 1
        return found

    def _tag_biomarkers(self, text: str) -> list[Mention]:
        spans: list[tuple[int, int, _Biomarker]] = []
        for marker in self._biomarkers:
            for match in marker.pattern.finditer(text):
                spans.append((match.start(), match.end(), marker))
        # Longest first, so "KRAS G12C" wins over the "KRAS" inside it.
        spans.sort(key=lambda span: (span[0] - span[1], span[0]))
        kept: list[tuple[int, int, _Biomarker]] = []
        for span in spans:
            if all(span[1] <= other[0] or span[0] >= other[1] for other in kept):
                kept.append(span)
        kept.sort(key=lambda span: span[0])

        statuses: list[str | None] = [None] * len(kept)
        for index in range(len(kept) - 1, -1, -1):
            start, end, marker = kept[index]
            next_start = kept[index + 1][0] if index + 1 < len(kept) else len(text)
            previous_end = kept[index - 1][1] if index > 0 else 0
            after = re.split(r"[.;]", text[end : min(next_start, end + 28)])[0]
            before = re.split(r"[.;]", text[max(previous_end, start - 28) : start])[-1]
            status = self._status(marker, before, after)
            if status is None and index + 1 < len(kept) and _JOINER.match(text[end:next_start]):
                # "ER/PR positive": the first name takes the status of the second,
                # when that status is one this kind of biomarker can have.
                inherited = statuses[index + 1]
                if inherited and f"bio:{marker.key}:{inherited}" in self.concepts:
                    status = inherited
            statuses[index] = status or marker.default_status

        found = []
        for (start, end, marker), status in zip(kept, statuses, strict=True):
            concept_id = f"bio:{marker.key}:{status}"
            if status and concept_id in self.concepts:
                found.append(Mention(start, end, concept_id, self._negated(text, start, end)))
        return found

    @staticmethod
    def _status(marker: _Biomarker, before: str, after: str) -> str | None:
        if re.match(r"\s*(?:status|testing|test|result|score|expression level)\b", after) or (
            re.search(r"\b(?:any|regardless of|irrespective of|unknown)\s*$", before, re.I)
        ):
            return None  # "any HER2 status", "HER2 testing": the text names no status
        head = after[:2].replace(" ", "")
        if head.startswith("+"):
            return "positive" if marker.kind != "gene" else "mutated"
        if re.match(r"\s?[-−–](?![A-Za-z0-9])", after):
            return "negative" if marker.kind != "gene" else "wildtype"
        for status, pattern in _STATUS_RULES[marker.kind]:
            if pattern.search(after):
                return status
        tail = before[-22:]
        for status, pattern in _STATUS_RULES[marker.kind]:
            if re.search(rf"(?:{pattern.pattern})\w*(?:\s+(?:for|in|of))?\s*$", tail, re.I):
                return status
        return None

    @staticmethod
    def _negated(text: str, start: int, end: int) -> bool:
        # A denial reaches to the end of its clause: "no prior chemotherapy for metastatic
        # disease" denies the chemotherapy, not the metastatic disease.
        clause = re.split(r"[.;:]|\b(?:and|but|who|for|in)\b", text[:start])[-1]
        if _NEGATION_BEFORE.search(clause) and not re.search(
            r"negative for\s*$|not limited to", clause, re.I
        ):
            return True
        return bool(_NEGATION_AFTER.match(text[end : end + 20]))
