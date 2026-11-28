# P3 — Eligibility criteria → graph (Days 4–5). The core of the project.

Read CLAUDE.md. This step turns free-text eligibility into (:Criterion)-[:ABOUT]->(:Concept).

1. `pipeline/llm.py`: provider-agnostic adapter (Gemini and OpenAI) using each provider's official SDK and
   structured/JSON-schema output. Model from env; check the providers' current model names (do not guess —
   pick a cheap fast "flash/mini"-class model and document it in README). Cache on disk:
   `data/cache/llm/<sha256>.json`, key = model + PROMPT_VERSION + input text. Concurrency limit + tenacity.
2. Rule-based pre-parser first (no LLM): age, sex, healthy volunteers come from structured fields; regex for
   ECOG/Karnofsky, common labs (ANC, platelets, creatinine, bilirubin, ALT/AST) with operator/value/unit.
3. LLM parser (`pipeline/parse_criteria.py`) for the rest. Pydantic schema per atomic criterion:
   kind INCLUSION|EXCLUSION, category (condition, prior_therapy, biomarker, lab, performance_status,
   comorbidity, pregnancy, other), concept name, negated, operator, value, unit, time window,
   source_span (exact substring of the original text — verify it IS a substring; drop if not).
   Prompt in `pipeline/prompts/criteria_v1.md`, versioned.
4. Concept normalisation: map concept names to MeSH (exact/synonym match via Condition full-text index,
   then vector similarity fallback with a threshold); create (:Concept)-[:SAME_AS]->(:Condition) only above
   threshold, else keep the Concept unlinked. Biomarkers normalised by a small curated table
   (`data/biomarkers.csv`: HER2, ER, PR, EGFR, ALK, ROS1, KRAS, BRAF, PD-L1, MSI-H, BRCA1/2 …).
5. Load into the graph via `queries/load_criteria.cypher`. Commit `data/criteria/*.jsonl` so judges never
   need a key.
6. Quality report `docs/PARSING_QUALITY.md`: parse coverage, % criteria linked to a concept, and a manual
   spot-check of 30 random criteria (I will review these — list them in a table with source_span).

Exit check: ≥ 95% of focus trials parsed; build is idempotent; report generated; `make check` passes.
Stop and show me the quality report before moving on.
