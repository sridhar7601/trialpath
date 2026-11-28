# Versions

Recorded on 2026-11-27 (macOS, Apple silicon). The three Relate packages are pinned to
one release so a query means the same thing in the CLI, in Python and in the browser.

## Relate

| Component | Version | Where it is pinned | How it was checked |
|---|---|---|---|
| `relate` CLI | 1.4.0 | `RELATE_VERSION` in `Makefile` (prints a note on mismatch) | `relate --version` printed `Relate v1.4.0`; `relate --mode envelope "RETURN 1 AS ok"` returned one row, exit 0 |
| `relate-db` (Python) | 1.4.0 | `relate-db==1.4.0` in `pyproject.toml`, hashes in `uv.lock` | `tests/test_relate_smoke.py` compares `relate.__version__` with the pin |
| `@relate/relate-wasm` (browser) | 1.4.0 | To be pinned in `web/package.json` in P6 | Not installed yet. The npm registry listed 1.4.0 as latest on the date above |
| Relate agent skill | 1.4.0 | Installed by `relate skill install --agent claude-code` | `version: 1.4.0` in the installed `SKILL.md` |

Relate 1.4.0 was published on 2026-11-27. The installer verified the release signature
(`relate-release`, ED25519 key `SHA256:BfnIA0YD0h+ldihdq8V1k/xFY91lm8mRCuVS21+3kzA`) and the
binary's SHA-256 before installing.

The installer always installs the newest release:

```bash
curl -sSfL https://relatedb.ai/install.sh | bash
```

If a newer release is out by the time you run this, `make setup` prints a note. The Python
side is unaffected, because `relate-db` is pinned.

On the date above the docs index at <https://relatedb.ai/docs/llms.txt> still named 1.3.0 as
the current release, and the docs changelog had no 1.4.0 entry. The 1.4.0 notes are on the
[GitHub release](https://github.com/relatedb/relate/releases/tag/v1.4.0).

## Data snapshot

Fetched by `make data` on 2026-11-28. The same values are stored next to the data: in
`data/raw/trials_manifest.json` (git-ignored) and in the `source` block of
`data/mesh_tree.json` (committed).

| Source | Version | What was taken |
|---|---|---|
| ClinicalTrials.gov API | 2.0.5, data of 2026-11-27 | 3,817 recruiting interventional trials: breast cancer 1,873, colorectal cancer 1,187, non-small cell lung cancer 1,093 (a trial under two conditions is stored once) |
| NLM MeSH descriptors | 2026 (`desc2026.gz`, SHA-256 `ccd4d0d3…c8716dd`) | 1,476 descriptors of branches C and D: the terms the trials use and all their ancestors, with 2,040 parent links |

MeSH 2027 was not published on that date. `MESH_YEAR` in `.env` chooses another year.

## Toolchain

| Tool | Version used | Notes |
|---|---|---|
| Python | 3.12 (`.python-version`) | `requires-python = ">=3.11"`; `uv` downloads 3.12 if it is missing |
| uv | 0.11.27 | Every Python dependency is locked in `uv.lock` |
| PyTorch | 2.15.0 | On Linux the CPU-only build is installed (`tool.uv.sources` in `pyproject.toml`) |
| Node.js / npm | 26.8.2 / 11.19.1 | Used from P6 (web app) |
| GNU Make | 3.81 | The version macOS ships |
