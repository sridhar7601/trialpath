# P1 — Data fetch (Day 2)

Read CLAUDE.md. Build `pipeline/fetch_trials.py` and `pipeline/fetch_mesh.py`.

fetch_trials.py
- ClinicalTrials.gov API v2: `GET https://clinicaltrials.gov/api/v2/studies` with `query.cond`,
  `filter.overallStatus=RECRUITING`, `query.term=AREA[StudyType]INTERVENTIONAL` (verify syntax against the
  live API docs first), `pageSize=1000`, follow `nextPageToken`. Request only needed fields.
- Focus set from config: breast cancer, non-small cell lung cancer, colorectal cancer (configurable list).
- Save one JSON per study under `data/raw/trials/NCTxxxx.json`; skip existing unless `--refresh`.
- Polite: httpx with timeouts, tenacity retries with backoff, max ~5 req/s, User-Agent with repo URL.
- Write `data/raw/trials_manifest.json` (fetch date, query, count) — the README will cite the snapshot date.
- Use `derivedSection.conditionBrowseModule.meshes` for each trial's MeSH condition IDs.

fetch_mesh.py
- Download the current NLM MeSH descriptor file (official nlm.nih.gov source; confirm the current year URL).
- Parse streaming (iterparse). Output `data/mesh_tree.json`: {meshId, name, treeNumbers[]} only for the
  C (Diseases) and D (Chemicals and Drugs) branches. Derive parent edges from tree numbers
  (C04.588.180 → C04.588). Keep only descriptors reachable as ancestors of conditions in the focus set
  + their drug descendants used by trial interventions, to keep the graph small. Log counts.

Tests: parse a small fixture of 2 studies and a tiny MeSH XML fixture; tree-number parent logic.
Exit check: counts printed, re-run is a no-op, `make data` works, `make check` passes.
