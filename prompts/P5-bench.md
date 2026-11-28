# P5 — TREC Clinical Trials 2022 benchmark (Day 7)

Goal: numbers that prove the graph helps. Data: https://trec.nist.gov/data/trials2022.html
(50 patient topics, qrels with 0 = not relevant, 1 = excluded, 2 = eligible). Read the overview paper's
evaluation section first and follow its metric definitions.

1. `bench/fetch.py`: download topics + qrels; fetch only the **judged** trials for the topics from the
   TREC corpus (or ClinicalTrials.gov by NCT ID if the snapshot is unavailable — document which).
   Build a separate store `bench/trec.rl` with the same pipeline (P2+P3), reusing the LLM cache.
2. Topic → patient JSON via the same LLM adapter (cached, committed in `bench/topics_parsed/`).
3. Systems (re-ranking the judged pool per topic — say so in the README):
   a. BM25 / full-text only  b. vector only  c. hybrid (RRF)  d. **TrialPath** (hybrid + graph + criteria verdicts).
4. Metrics: nDCG@10, P@10 (eligible = 2), MRR, plus **exclusion precision/recall**: of trials TrialPath marks
   EXCLUDED, how many are qrel 1. Bootstrap 95% CI. Use a standard library (ir_measures or pytrec_eval).
5. `bench/results.md` (table + one chart PNG) and `make bench`. Commit the run JSON.

Honesty rule: report whatever comes out. If TrialPath loses on a metric, say so and why.
Exit check: `make bench` reproduces results.md from cache without any key.
