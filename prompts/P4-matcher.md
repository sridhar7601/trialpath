# P4 — Matcher + CLI demo (Day 6)

Read CLAUDE.md "Matching algorithm" — implement exactly that, every verdict with evidence.

1. `data/patients/*.json`: 3 realistic **fictional** patients (e.g. HER2+ metastatic breast cancer post
   trastuzumab, ECOG 1, Chennai; EGFR+ NSCLC with brain mets, Boston; MSI-H colorectal, age 72, London).
   Schema: age, sex, location (lat/lon), conditions, biomarkers, prior therapies, labs, ECOG.
2. `queries/match_candidates.cypher` (graph route with quantified path `(c)(()-[:BROADER]->()){0,3}(a)`),
   `queries/match_hybrid.cypher` (vector + full-text SEARCH fused by reciprocal rank),
   `queries/check_criteria.cypher` (per trial: each criterion MET / VIOLATED / UNKNOWN with the path),
   `queries/nearest_sites.cypher` (point.distance, km, top 3 recruiting sites).
   The patient is passed only as a `$patient` map parameter (never written), so the same queries run
   read-only in Python, WASM and MCP.
3. `pipeline/match.py` engine + `trialpath match data/patients/her2_breast.json` typer CLI with rich output:
   ranked list, verdict badge, near-miss reason ("would qualify if …" quoting source_span), distance to
   nearest site, and `--explain NCT…` printing the evidence path. `--json` for agents.
4. Unit tests for verdict logic (MET/VIOLATED/UNKNOWN combos), and a golden test on the 3 patients.

Exit check: `make demo` runs all 3 patients in < 5 s total on the built graph; outputs look right to a
clinician (I will review); `make check` passes.
