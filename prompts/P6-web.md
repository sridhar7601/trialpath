# P6 — Browser app on Relate WASM (Days 8–10). This is what judges open first.

Read CLAUDE.md and https://relatedb.ai/docs/guides/embed/browser.md and reference/api/wasm.md.
WASM facts: in-memory or `opfs://` store only (no .rl), no transactions, OPFS only in a dedicated worker,
data loaded through parameters (`UNWIND $rows`), vector + full-text SEARCH supported.

1. `web/`: Vite + React + TypeScript strict, `@relate/relate-wasm` pinned to the CLI's version.
   `src/worker/relate.worker.ts` owns the DB: first load → fetch seed chunks → apply schema → UNWIND batches,
   with progress events; then persist to `opfs://trialpath` and reuse on later visits (version-stamped; rebuild
   if seed version changes). Queries come from the same `queries/*.cypher` files (import as raw strings).
2. Patient intake (no key needed): age, sex, location (city search from a small bundled gazetteer or browser
   geolocation with consent), conditions (autocomplete via the Condition full-text index), biomarkers, prior
   therapies, ECOG, key labs. "Load example patient" buttons for the 3 demo patients.
   Optional "Paste a clinical note" → extraction with the user's own Gemini/OpenAI key, called directly from the
   browser, key kept in memory only, never stored; clearly labelled.
3. Results: ranked trial cards (verdict badge, near-miss reason, nearest site + km, phase, link to
   ClinicalTrials.gov). Click a card → evidence graph (Cytoscape.js) highlighting patient → concept → criterion
   → trial paths, plus the exact criterion sentences. A "Show Cypher" toggle that shows the query that ran and
   its timing (judges love this).
4. Privacy banner: "Runs entirely in your browser. Your answers never leave this device." — and make it true
   (no analytics, no external calls except seed + model files from the same origin; self-host the MiniLM model
   files under `web/public/models/`).
5. Deploy with GitHub Actions to GitHub Pages. Lighthouse: performance ≥ 80, accessibility ≥ 90. Mobile layout works.
6. Playwright e2e: load page → example patient → ≥ 1 ELIGIBLE → open evidence view.

Exit check: live URL works in a fresh incognito Chrome; first load < 10 s, cached < 2 s; e2e green.
