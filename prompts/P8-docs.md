# P8 — README, tests, CI, feature freeze (Day 12)

README.md structure (judges read top to bottom; first screen must sell it):
1. One-line pitch + live demo link + 2-min video link + screenshot/GIF.
2. The problem (who, why it hurts: <5% of adult cancer patients join trials; eligibility is the main barrier — verify
   and cite any statistic you use) and what TrialPath answers.
3. **Try it in 60 seconds**: (a) live link, (b) `git clone … && make setup demo`, (c) MCP with Claude.
4. How Relate is used — table: feature → where in code (CLI, relate-db, WASM+OPFS, MCP, vector/full-text SEARCH,
   point index, quantified path patterns, .rl single file). Include 2 real Cypher queries.
5. Graph model diagram (Mermaid) + matching algorithm in 6 lines.
6. Benchmark results table from bench/results.md.
7. Full rebuild instructions; LLM provider/model and where the key goes (`.env`); costs observed.
8. Tools used: Relate version, third-party libs, data sources + licenses (ClinicalTrials.gov, NLM MeSH, TREC),
   **AI tools: Claude Code (and models), Gemini/OpenAI for parsing** — honest description.
9. Limitations + "Not medical advice". 10. License.

Also: fresh-clone test in a clean container (Linux) of `make setup demo bench`; fix anything that breaks.
CI: lint, types, tests, build web, e2e. Add repo topics `relate`, `relate-neo4j-hackathon`, description, website URL.
Freeze: after today only bug fixes.
