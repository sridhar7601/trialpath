# P7 — MCP + agent skill (Day 11)

1. `mcp/README.md` + config blocks for Claude Code, Claude Desktop and Cursor using
   `relate serve --mcp stdio --database data/trialpath.rl --read-only` (follow
   https://relatedb.ai/docs/guides/agents/connect-over-mcp.md exactly).
2. `skills/trialpath/SKILL.md`: teaches an agent the TrialPath graph model, the stored queries in `queries/`,
   and the workflow (build patient params → candidates → criteria check → explain → nearest site), with the
   rule "every claim must cite a returned path or criterion source_span". Installable by copying into
   `.claude/skills/`.
3. `mcp/demo_transcript.md`: a real recorded session where Claude answers "Find trials for this patient and
   tell me why the top excluded one was excluded" using only MCP tool calls. The patient is passed as the
   `$patient` parameter, so the store stays read-only.

Exit check: a fresh Claude Code session with the config answers the demo question correctly via MCP.
