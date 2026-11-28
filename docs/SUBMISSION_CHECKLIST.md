# Submission checklist (tick every box before Dec 10 submit)

## Eligibility & rules
- [ ] Project started on/after Nov 11 2026 (git history proves it)
- [ ] Only public data; nothing from Saama; employer OK if this counts as work
- [ ] No API keys in repo or git history (`git log -p | grep -iE "api[_-]?key|AIza|sk-"` is empty)
- [ ] Relate logo/mascot not modified; no claim of Neo4j endorsement

## GitHub repo
- [ ] Public · topic **`relate`** · topic `relate-neo4j-hackathon` · Apache-2.0 LICENSE
- [ ] Description + website (live demo URL) set
- [ ] README: pitch, live link, video, 60-second quickstart, Relate usage table, model, benchmark, tools/AI used, limitations
- [ ] Fresh clone → `make setup demo` works on macOS and Linux
- [ ] CI green; GitHub Release holds `trialpath.rl` + seed bundle

## Demo
- [ ] Live link works in incognito, desktop + phone
- [ ] Every core feature works with **no key**
- [ ] Video ≤ 2:00, own recording, no copyrighted music, viewable without login

## Devpost form
- [ ] Title, tagline, description (problem → solution → Relate → results → limitations)
- [ ] Repo link · live link · video link · 4–6 screenshots
- [ ] Statement: Relate capabilities used · third-party tools/data · AI tools (Claude Code + models, Gemini/OpenAI for parsing)
- [ ] LLM provider + model + where the judge's key goes
- [ ] Submitted (not just saved) · re-checked after submit
