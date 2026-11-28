# TrialPath — 14-day win plan

Today: Fri Nov 27. Internal submit: **Thu Dec 10 (IST)**. Hard deadline: **Sat Dec 12, 7:30 AM IST**.
Rhythm: ~4 h/day. Each phase has an **exit check**; don't start the next phase until it passes.
Prompts for Claude Code are in `prompts/` — paste one phase at a time.

| Day | Date | Phase | Exit check |
|---|---|---|---|
| 1 | Nov 27–28 | P0 Setup + Devpost draft | `relate --version` OK, repo public with topic `relate`, Devpost project created |
| 2 | Nov 29 | P1 Data fetch | ~5k recruiting trials (focus set) + MeSH tree on disk, cached, re-runnable |
| 3 | Nov 30 | P2 Graph build | `trialpath.rl` built; schema + indexes; counts query in README |
| 4–5 | Dec 1–2 | P3 Criteria → graph (LLM) | ≥ 95% of trials parsed, validated, cached & committed; concept normalisation to MeSH |
| 6 | Dec 3 | P4 Matcher + CLI | `make demo` prints ELIGIBLE / NEAR_MISS / EXCLUDED with paths for 3 sample patients |
| 7 | Dec 4 | P5 TREC benchmark | `bench/results.md` with BM25 vs vector vs hybrid vs TrialPath (nDCG@10, P@10, exclusion F1) |
| 8–10 | Dec 5–7 | P6 Web app (WASM) | Live on GitHub Pages; loads < 10 s first time, < 2 s cached; full flow works with no key |
| 11 | Dec 8 | P7 MCP + agent skill | Claude Code / Claude Desktop answers "find trials for this patient" via MCP, read-only |
| 12 | Dec 9 | P8 README, tests, CI — **feature freeze** | Fresh clone → `make setup demo` passes on Mac + Linux; CI green |
| 13 | Dec 10 | P9 Video, screenshots, Devpost text — **submit** | Video ≤ 2:00 public; all Devpost fields filled; submitted |
| 14 | Dec 11 | Buffer | Fix only. Re-verify repo public + topic + video link in an incognito window |

## Focus dataset (decide on Day 2, keep it fixed)

Recommended: **recruiting interventional trials for breast, lung (NSCLC) and colorectal cancer**, sites worldwide
(~4–6k trials). Oncology has the richest eligibility logic (biomarkers like HER2/EGFR, prior lines of therapy,
ECOG) — that is where graph reasoning visibly beats keyword search. The benchmark uses the separate TREC corpus.

## Why each feature exists (map to rubric)

- MeSH `BROADER` traversal → patients say "triple-negative breast cancer", trials say "breast neoplasms" (Relate 30).
- Criterion → Concept graph → explains *why* excluded, with the exact sentence (Relate 30, Usefulness 20).
- Near-miss → "you would qualify if your ECOG were ≤1" — the feature nobody else has (Creativity 10).
- Point index + `point.distance` → nearest recruiting site (Functionality 25).
- WASM + OPFS → private, zero-install, judge opens a link (Relate 30, Docs 15).
- MCP + skill → doctors' agents can use the same graph (Relate 30, Creativity 10).
- TREC benchmark → numbers, not claims (Functionality 25, credibility).

## Risks and fallbacks

| Risk | Fallback |
|---|---|
| WASM load slow with many criteria nodes | Shrink focus set; load criteria lazily per candidate trial; int8 embeddings |
| LLM parsing cost/quality | Gemini Flash-class model, cache everything, parse only focus set + TREC rerank pool; rule-based parser for age/sex/ECOG |
| TREC corpus too large | Re-rank the judged pool only (standard; say so in README) |
| Relate WASM bug | Report it on the Relate GitHub issues (judges notice); keep the CLI/Python path as the primary demo |
| Running late | Cut order: MCP polish → benchmark baselines (keep TrialPath + BM25) → web graph animation. Never cut README/video |
