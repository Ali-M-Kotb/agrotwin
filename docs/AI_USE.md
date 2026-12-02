# Use of artificial intelligence

The submission rules require stating where and how AI was used. This log covers this repository.

| When | Tool | What it did | Files | Human role |
|---|---|---|---|---|
| 13 Nov 2026 | Claude Code (Claude Opus 5.5, Anthropic) | Built the first Verdex planner: NASA data access, engine, robot bridge, web app | verdex_planner/ | Ali Kotb directed scope, reviewed output |
| 14 Nov 2026 | Claude Code (Claude Opus 5.5) | Merged the Verdex planner with the AgroTwin plan (Yaseen Abdelal's plan, itself drafted with Claude). Wrote the daily FAO-56 water balance, replay and ranking, economics, Scout fusion and twin experiment, validation wall, Council and Number Auditor, Field Card, Arabic/English UI, tests and these docs | agrotwin/backend, frontend, qa, tests, contracts, docs, scripts | team reviews before submission |
| 14 Nov 2026 | Claude subagent (research) | Searched for Egyptian crop prices, yields and costs. Every quoted row cites a page the agent opened; the rest are tagged assumption | data/prices.csv | team to spot-check sources |
| 14 Nov 2026 | Claude subagent (content) | Wrote the Arabic/English glossary and blind-spot library | content/*.json | **native Arabic review pending** (every string is flagged) |
| 14 Nov 2026 | Claude Code (Claude Opus 5.5) | Merged Yaseen Abdelal's AgroTwin repo (itself built with opencode/big-pickle agents): adopted curve-number runoff, FAO-verified Kc values and the v1 contracts; built the interactive NASA GIBS map, Simple/Advanced modes, field drawing, saved farms and the installable web app | backend/contract.py, contracts/v1, frontend/map.js, frontend/* | team reviews before submission |
| 14 Nov 2026 | Claude Code (Claude Opus 5.5) | Backtest (qa/backtest.py), climate-adjusted replay, Open-Meteo planner and outlook, map-first redesign, sample cases (docs/SAMPLE_CASES.md) | qa/, backend/outlook.py, frontend/*, scripts/sample_cases.py | team reviews before submission |
| 14 Nov 2026 | Claude Code (Claude Opus 5.5) | Time machine, canal mode, stress test, Egyptian Arabic voice script, lens differences, methods page (frontend/methods.html) | backend/unique.py, backend/app.py, frontend/* | team reviews before submission; Egyptian Arabic script needs native review |
| 14 Nov 2026 | Claude Code (Claude Opus 5.5) | Field Pulse model design, training and test scripts; voice assistant (rules engine, Claude tool loop, number auditor, chat UI); AGENTS.md and agents/ board adapted from Yaseen Abdelal's repo; CONTINUE.md | backend/pulse.py, backend/chat.py, qa/pulse_train.py, frontend/chat.js, AGENTS.md, agents/ | team reviews; the model's test results are computed by the script |
| 15 Nov 2026 | Claude Code (Claude Opus 5.5) | Plan Mode (planner, plan agent, UI), Field Pulse v2 training on GIBS-decoded MODIS, uncertainty layer (price, canal, FAO-29 salinity), independent ET validation, analog-skill test | backend/planner.py, plan_agent.py, econ.py, replay.py, frontend/plan.js, qa/*.py, scripts/gibs_fetch.py | team reviews; results computed by scripts |
| 15 Nov 2026 | Claude Code (Claude Opus 5.5) | Prithvi-EO-2.0 integration (loader, embeddings, crop head scaffold, check script); model weights by NASA and IBM, not trained by us | backend/prithvi.py, scripts/prithvi_check.py | team reviews |
| run time, optional | NVIDIA Nemotron-3 Ultra (NVIDIA Build API) or Claude | Answers farmers' open questions in Plan Mode and the assistant from AgroTwin's computed facts; every number audited; offline rule engine otherwise | backend/llm.py, plan_agent.py, chat.py | — |
| run time, optional | Claude Opus 5.5 via API | Voice assistant may choose tools and phrase the answer; numbers are audited against tool results, rules-engine fallback | backend/chat.py | — |
| run time, optional | Claude Opus 5.5 via API | Council advisors may phrase explanations from the structured result. The Number Auditor blocks any number it cannot trace; fixed templates are the fallback (used when no API key is set) | backend/council.py | — |

| 15 Nov 2026 | OpenAI Codex | Removed repetitive source headers, revised interface wording and styling, and prepared revised presentation files | frontend/, source comments, presentation outputs | Human review pending |
| 2 Dec 2026 | Claude Code (Claude Opus 5.5) | Cloud versions of the leaf model (ONNX export + parity check) and Whisper (in-browser), robot-upload token on the public site, packaging and docs (v0.7.0) | scripts/export_leaf_onnx.py, backend/disease.py, backend/leafprep.py, frontend/whisper.js, frontend/chat.js, backend/app.py | Ali Kotb directed and reviews |
| 2 Dec 2026 | Claude Code (Claude Opus 5.5) | v0.8.0: farmland check (three satellite sources) and its OSM validation, 7 new crops from FAO-56/FAOSTAT/quoted prices, legal and soil rules, market-risk warnings, neighbour groups with market-aware coordination, seed exchange, shared storage | backend/landcheck.py, rules.py, community.py, store.py, unique.py, crops.py, data/prices.csv, frontend/together.js, qa/land_check.py | Ali Kotb directed and reviews; prices and crop rows need an agronomist's check |

Not AI-generated by us: the Verdex robot hardware, firmware and the leaf-disease model
(trained by Ali Kotb and Mostafa Dawood before the hackathon; disclosed as prior work), and
all NASA, MODIS and SoilGrids data.

Development assistance is documented centrally in this log. Generated result files retain
their `generated_by` metadata. Repetitive authorship comments were removed from source files
during the presentation and interface cleanup on 15 Nov 2026. No NASA logos, flags or insignia are used. Any
AI-generated image or video in the submission must carry a visible AI watermark.
