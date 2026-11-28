# TrialPath — project memory for Claude Code

> Private, explainable clinical-trial matching on an embedded Relate graph.
> "Which recruiting trials fit this patient, where is the nearest site, and exactly
> which criterion rules out each of the others?"

This repo is an entry to the **Relate by Neo4j Hackathon** (Devpost). The goal is 1st place.
Every decision is made against the judging rubric below. Read this file fully before any task.

## Hard deadline and rules (non-negotiable)

- Submit by **Fri Dec 11 2026, 6:00 PM PST = Sat Dec 12, 7:30 AM IST**. Internal target: feature freeze **Dec 9**, submit **Dec 10**.
- Public GitHub repo, **topic `relate`** (required) + `relate-neo4j-hackathon`. License: Apache-2.0.
- Must make meaningful use of Relate (CLI, embedded Python, WASM, MCP, hybrid retrieval).
- README must let a judge install and run it. Demo: video ≤ 2 min **or** live link (we ship both).
- Submission must list Relate capabilities, third-party tools, and AI tools used (incl. Claude Code).
- LLM use: judges bring their own keys. State provider + model + where the key goes. **Never commit keys.**
  Every core feature must work **without any key** (parsed data is pre-computed and committed).
- Public data only. No employer (Saama) data, code, or confidential info.
- Do not modify the Relate logo/mascot; do not imply Neo4j endorsement.

## Judging rubric (100 pts) → what it means for this repo

| Criterion | Pts | Our answer |
|---|---|---|
| Relate & connected context | 30 | Graph is the matcher (MeSH hierarchy traversal, criterion→concept paths, site geo). Relate on 4 surfaces: CLI, Python, WASM, MCP. Judge runs it in <2 min. |
| Functionality & completeness | 25 | End-to-end: data → graph → match → explain → near-miss → nearest site, in browser and CLI. |
| Usefulness | 20 | Patients/caregivers, oncologists, research coordinators. Privacy: patient data never leaves the device. |
| Documentation & reproducibility | 15 | README with 3 paths: live link, `make demo`, full rebuild. Pinned versions. CI. |
| Creativity | 10 | Near-miss "you'd qualify if…", eligibility-as-graph, TREC benchmark with exclusion-aware metrics, agent skill. |

## Architecture

```
pipeline/ (Python 3.11+, uv)          data/                     web/ (Vite + React + TS)
  fetch_trials.py  CT.gov API v2  ──►   raw/ (gitignored)          Relate WASM in a module worker
  fetch_mesh.py    NLM MeSH XML   ──►   mesh_tree.json             seed JSON loaded via UNWIND
  parse_criteria.py LLM (cached)  ──►   criteria/*.json (commit)   OPFS cache after first load
  embed.py         MiniLM-L6-v2   ──►   embeddings (int8)          Xenova/all-MiniLM-L6-v2 in browser
  build_graph.py   relate-db      ──►   trialpath.rl (release)     Cytoscape.js path view
  match.py         engine + CLI                                  
bench/ TREC CT 2022 harness              mcp/ relate serve --mcp + agent skill (skills/trialpath/SKILL.md)
queries/*.cypher  single source of truth for every query (used by Python, WASM, MCP skill)
```

### Graph model (keep in sync with `docs/MODEL.md` and `queries/schema.cypher`)

```
(:Trial {nct, title, briefSummary, phase, status, minAgeYears, maxAgeYears, sex, healthyVolunteers, embedding})
(:Condition {meshId, name, treeNumbers})-[:BROADER]->(:Condition)        // from MeSH tree numbers
(:Trial)-[:STUDIES]->(:Condition)
(:Trial)-[:TESTS]->(:Intervention {name, type})
(:Trial)-[:HAS_CRITERION]->(:Criterion {id, kind: 'INCLUSION'|'EXCLUSION', category, text, operator, value, unit})
(:Criterion)-[:ABOUT]->(:Concept {id, name, kind})                       // kind: condition|drug|biomarker|procedure|lab|status
(:Concept)-[:SAME_AS]->(:Condition)                                      // normalisation to MeSH where possible
(:Trial)-[:AT_SITE]->(:Site {id, facility, city, country, location: point({latitude, longitude})})
(:Trial)-[:SPONSORED_BY]->(:Sponsor {name})
```

**The patient is never stored.** Every match query takes the patient as one `$patient` map parameter
(age, sex, location, conditionMeshIds, conceptIds, labs, ecog). This keeps every store read-only and lets the
exact same queries run in Python, WASM and over a `--read-only` MCP server.

Indexes: unique constraints on keys; `VECTOR INDEX` on `Trial.embedding` (cosine, 384);
`FULLTEXT INDEX` on Trial(title, briefSummary) and Condition(name) and Concept(name); `POINT INDEX` on Site.location.

### Matching algorithm (explainable by construction)

1. **Candidates** = graph route ∪ text route
   - Graph: patient conditions → `BROADER{0,3}` ancestors ← `STUDIES` ← Trial (quantified path pattern).
   - Text: hybrid SEARCH (vector + full-text, reciprocal-rank fusion) over trial text.
2. **Hard filters**: status RECRUITING, age range, sex, healthy volunteers.
3. **Criterion check** per candidate, each criterion → `MET | VIOLATED | UNKNOWN` by walking
   `Criterion-[:ABOUT]->Concept` against the patient's concepts (through `SAME_AS`/`BROADER`).
4. **Verdict**: `ELIGIBLE` (0 violated) · `NEAR_MISS` (exactly 1 violated, report it) · `EXCLUDED`.
5. **Rank**: eligible first; score = graph proximity (hop distance) + retrieval score + share of MET criteria.
6. **Explain**: return the path(s) for every verdict; nearest site via `point.distance`.

Every verdict must carry its evidence path. No path → `UNKNOWN`, never a guess.

## Engineering conventions (quality bar)

- Relate dialect: run `relate skill install --agent claude-code` once; follow the skill. Check every new
  query with `EXPLAIN`; parameters only (`$name`), never string-concatenated Cypher.
- All Cypher lives in `queries/*.cypher` with a header comment (purpose, params, returns). Python and the
  web app load the same files. No inline query strings elsewhere.
- Writes: batched `UNWIND $rows AS r MERGE ...` (1–5k rows/statement). Idempotent: re-running the build
  produces the same graph.
- LLM calls: provider-agnostic adapter (`pipeline/llm.py`), provider/model from env (`LLM_PROVIDER`,
  `LLM_MODEL`, `GEMINI_API_KEY` / `OPENAI_API_KEY`, or for `vertex` a service-account key through
  `GOOGLE_APPLICATION_CREDENTIALS` + `GOOGLE_CLOUD_PROJECT`). Structured output validated with Pydantic; on-disk
  cache keyed by `sha256(model + prompt_version + text)`. Retries with backoff. Never block a build on a
  missing key: fall back to committed cache.
- Python: type hints, `ruff` + `mypy --strict` clean, `pytest` for every module. Config via `pydantic-settings`.
- Web: TypeScript strict, ESLint, Relate runs only inside a worker; UI never blocks.
- Pin versions: relate CLI + `relate-db` + `@relate/relate-wasm` to the same release; record it in README.
- Determinism: fixed seeds, sorted outputs, stable IDs. Commit small derived data; large artifacts go to a
  GitHub Release (`trialpath.rl`, seed bundle).
- Do not break what works: run `make check` (lint + types + tests + a smoke match) before every commit.
- Honesty: README has a "Limitations" section (not medical advice, parsing errors possible, data snapshot date).

## Commands (keep current)

```
make setup      # uv sync, npm ci, verify relate --version
make data       # fetch trials + MeSH (cached)
make parse      # LLM criteria parsing (uses cache; needs key only for uncached trials)
make graph      # build data/trialpath.rl + web seed
make demo       # CLI demo on 3 sample patients
make web        # dev server
make bench      # TREC CT 2022 benchmark → bench/results.md
make check      # lint + types + tests + smoke
```
