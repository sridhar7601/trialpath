# P2 — Graph build (Day 3)

Read CLAUDE.md (graph model section is the contract).

1. `queries/schema.cypher`: unique constraints on Trial.nct, Condition.meshId, Concept.id, Site.id,
   Intervention key, Sponsor.name; FULLTEXT indexes (Trial title+briefSummary, Condition.name, Concept.name);
   POINT INDEX on Site.location; VECTOR INDEX on Trial.embedding (384, cosine). Use the exact Relate syntax
   from the skill/docs; validate each with EXPLAIN or SHOW INDEXES.
2. `pipeline/embed.py`: sentence-transformers `all-MiniLM-L6-v2`, normalised, text = title + brief summary +
   conditions. Store float32 for the native graph; also export int8-quantised + scale for the web seed.
   Confirm the browser model `Xenova/all-MiniLM-L6-v2` gives cosine ≥ 0.99 vs Python on 5 sample texts
   (write that as a test using exported fixtures).
3. `pipeline/build_graph.py` (typer CLI): opens `data/trialpath.rl` with relate-db, applies schema, loads
   MeSH Conditions + BROADER, Trials, STUDIES, Interventions, Sites (point from geoPoint), Sponsors using
   batched `UNWIND $rows ... MERGE` from `queries/load_*.cypher`. Idempotent. Prints node/rel counts.
   Also exports `web/public/seed/` (chunked JSON, ≤ 5 MB each) with the same rows.
4. `queries/stats.cypher` + README snippet: counts by label/type; top conditions by trial count via
   `BROADER` roll-up using a quantified path pattern.

Tests: build on a 20-trial fixture into `:memory:`, assert counts and one BROADER roll-up.
Exit check: `make graph` builds in < 5 min; second run changes nothing (same counts); `make check` passes.
