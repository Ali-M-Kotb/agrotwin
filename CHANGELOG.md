# Changelog

## 0.8.5 — 4 Dec 2026: Upstash found under any Vercel prefix
- `backend/store.py` accepts the Upstash Redis settings whatever prefix Vercel gives them when the store is connected
  (e.g. STORAGE_KV_REST_API_URL), always with the read-write token.

## 0.8.4 — 3 Dec 2026: leaf model result reproduced on its full test set
- All 16,091 images behind the model's splits are restored (Plant Pathology 2020 added). On the complete 1,878-image
  test set the model scores 95.42 % single view, as served in the cloud (author reported 95.47 %, 1,792 vs 1,793
  correct); every class matches the author's count within one image.
- By source: robot camera, PlantVillage, PlantifyDr, apple-tree field 100 %; Plant Pathology orchards 98.6 %; potato
  field 98.2 %; AppleScabFDs 84.1 %; web photos 78.5 %; PlantDoc field photos 72.1 %. Real field photos remain the weak spot.

## 0.8.3 — 3 Dec 2026: leaf model re-tested on its restored data, new unknown-leaf threshold
- The model's training and test images, lost from a temporary folder, were re-downloaded from their six public sources
  (PlantVillage, PlantDoc and four Kaggle sets); 1,226 of 1,878 test images are back (Plant Pathology 2020 pending).
- Re-test, single view as served: 93.7 %. By source: robot camera, PlantVillage, PlantifyDr, apple-tree field 100 %;
  potato field 98 %; apple-scab orchard 84 %; web photos 78 %; PlantDoc field photos 72 %.
- "Not a leaf I know" threshold refitted on all 562 validation images with the same preprocessing as the cloud model:
  -3.52 (was -2.90, origin unrecorded): catches 6 of 8 non-leaf probes (was 5) and rejects 2 % of real leaves (was 0 %).
- Cloud model parity re-checked on 1,788 images: identical answers to PyTorch.

## 0.8.2 — 2 Dec 2026: the farmland check, measured
- `qa/land_check.py` → `qa/LANDCHECK.md`: 240 points labelled by people on OpenStreetMap across six regions of Egypt.
  False farmland (town, water or desert called farmland) 2.5 %; OSM farmland rejected 7.5 % (two of the three never
  turn green, so the label is likely out of date); accuracy where a verdict is given 92.6 %; 10 % sent to the farmer to confirm.
- New rule: land that stays green every season without crop swings is "uncertain, probably an orchard", not desert
  (assumption:land_evergreen). Young orchards in the new lands remain the weak spot and are listed in the report.
- Satellite answers are cached separately from the verdict, so `--rescore` re-tests a rule change without downloads.

## 0.8.1 — 2 Dec 2026: phone layout and the rules on screen
- Phones: the header shrinks to one or two rows; Plan my field, Neighbours & seeds and Field Card sit in a bottom bar.
- The result lists what is not suggested here and why (rice law, groundnut on clay), with sources; if the current
  rotation breaks a rule, the farmer is warned.

## 0.8.0 — 2 Dec 2026: a farmland check farmers can rely on, more crops, neighbours and a seed exchange
- **Is it farmland?** (`backend/landcheck.py`, `/api/land`): every pin is checked against three independent satellite
  records before any crop advice: ESA WorldCover 2021 (10 m, read straight from ESA's public cloud GeoTIFFs), NASA MODIS
  MCD12Q1 land cover (500 m, yearly) and NASA MODIS NDVI crop seasons (250 m). Towns, water and never-green desert get no
  advice and a reason; newly reclaimed desert farms are recognised by their crop seasons; rain-fed fields in dry years
  are kept with a note; mixed signals ask the farmer to confirm. The exact tapped point is checked (not the ~100 m site
  grid). A farmer can still say "this is my field" (flagged on every result). Tested against people's maps:
  `qa/land_check.py` → `qa/LANDCHECK.md` (OpenStreetMap land use across six regions of Egypt).
- **Matrouh demo moved onto a real field**: the old point (31.28, 27.35) is bare land that never greened; the new one
  (31.273, 27.350) is mapped cropland 750 m south.
- **19 crops** (was 12): onion, carrot, lentil, flax, groundnut, sunflower and sweet pepper, with FAO-56 Tables 11/12/22/23/24
  parameters, FAOSTAT 2024 Egyptian yields and quoted 2026 prices (onion and groundnut farm prices, sunflower contract
  price, carrot and pepper Obour wholesale, flagged). Cabbage, watermelon and sesame were tried and left out: no
  trustworthy 2026 farm-gate price. Barley, faba and sorghum yields now come from FAOSTAT instead of assumptions.
- **Rules from law and agronomy** (`backend/rules.py`): rice is never suggested outside the governorates allowed by
  Decision No. 32 of 2026; groundnut is not suggested on clay (FAO); carrots are penalised on heavy clay. Results list
  what was left out and why. Governorates from geoBoundaries (OpenStreetMap, ODbL).
- **Market-risk warning** on any suggestion with perishable vegetables (agree a buyer first; wholesale-priced crops say so).
- **Neighbours: plan together** (`/api/groups/*`, `frontend/together.js`): a 6-digit group code shared on WhatsApp; each
  farm adds its field (farmland-checked) and a PIN; coordination lowers the canal's busiest week AND keeps any perishable
  crop under 40 % of the group's area per season (price glut), with nobody giving up more than the chosen tolerance.
- **Seed exchange** (`/api/seeds*`): post seed you have or need; AgroTwin says whether it will still germinate by that
  crop's next sowing (extension seed-life tables, storage-adjusted), flags seed to swap now, and matches offers, wants
  and two-way swaps nearby. Location shown to ~1 km, phone only with consent, PIN-protected deletion.
- **Shared storage** (`backend/store.py`): Upstash Redis on Vercel when connected (KV_REST_API_URL/TOKEN), local files
  otherwise.

## 0.7.0 — 2 Dec 2026: the leaf model and speech recognition work on the cloud deployment
- **Leaf-disease model on Vercel**: the team's Verdex checkpoint (v2_deit3.pt, DeiT-III small) is exported to ONNX
  (`scripts/export_leaf_onnx.py` → `backend/models/leaf/`, int8, 22 MB) and run with onnxruntime when torch is not
  installed. Same weights and the same preprocessing as training (`backend/leafprep.py`); on the 495 held-out images
  still on disk the cloud model gives the same top-1 answer as PyTorch on every image (`leaf.json` → parity).
  `/api/health` now reports the model and its runtime.
- **Speech recognition without the laptop**: when the server has no local Whisper (the cloud deployment answers 501),
  the same model (Whisper small, int8) runs in the visitor's browser with transformers.js (`frontend/whisper.js`):
  downloaded once (~250 MB), cached, and the audio never leaves the device. The browser's own recogniser is still tried first.
- **Robot uploads are protected on the public site**: without `AGROTWIN_TOKEN` in the server environment, Scout runs,
  probe calibrations and telemetry are refused on Vercel (the old public default token is gone); the robot bridge sends the token.
- Cached NASA POWER weather is stored gzipped (`power_*.json.gz`, 128 MB → 26 MB) so the cloud bundle has room for the
  leaf model; `data_sources._read` reads both forms and new downloads are written gzipped.
- `requirements-dev.txt` holds pytest (kept out of the deployed bundle); `onnxruntime` added to `requirements.txt`.
- Tests: ONNX leaf model runs without torch; preprocessing matches the training transform; the Prithvi test skips
  when torch is not installed.

## 0.6.4 — 16 Nov 2026: a real interview before any plan, and plans the farmer can change
- Plan Mode asks every question (location, crops, area, salinity, canal water, priority) and re-asks one it did not understand.
- "I don't know" answers use a stated default that is said back to the farmer.
- Before planning, the farmer hears a recap of what they said and confirms ("make the plan" or "change something").
- "Change the plan" / "another plan" gives the next-best rotation with different main crops; each new request moves further down the list.
- A newly stated priority replaces the earlier one, and the reply says the plan was updated.
- Only a plain "make the plan" starts planning; mentioning "the plan" no longer repeats it.
- Small talk answered by the language model returns to the pending question.

## 0.6.3 — 16 Nov 2026: location first in Plan Mode, fresh start on every visit
- Plan Mode asks where the field is before anything else and never builds a plan without a confirmed location.
- New "use my location" button (GPS, with the nearest governorate named), governorate buttons, typed governorate names and pick-on-the-map.
- Changing the field location clears the old plan; crops named before the location are remembered.
- Every page load starts fresh: no saved chat session, Simple/Advanced choice or robot demo data carries over.
- Script and style links carry the version so browsers load new code after a deploy; the offline shell always revalidates.
- Tests: the interview order now starts with the location, plus a test that no plan is built before it.

## 0.6.2 — 15 Nov 2026: interface and presentation polish
- Centralised development disclosure in docs/AI_USE.md and retained generated result metadata.
- Removed repetitive source headers and provider branding from the interface.
- Revised field-planning copy in English and Arabic and improved contrast and spacing.
- Fixed open planner labels when switching between Arabic and English.
- Fixed crop suggestion routing and kept interview buttons aligned with the active question.
- Refreshed the offline app shell.

## 0.6.1 — 15 Nov 2026: real conversation (hybrid language-model chat)
- `backend/llm.py`: one interface for any provider, chosen from the key in `.env` (git-ignored): Anthropic (Claude),
  NVIDIA Build (`nvapi-…`, default `nvidia/nemotron-3-ultra-550b-a55b`), OpenCode or any OpenAI-compatible API
  (`LLM_BASE_URL`, `LLM_MODEL`). Last provider error shown in the UI.
- Hybrid chat in Plan Mode and the quick assistant: anything that changes the farm or asks a known question goes to the
  exact engines (instant, audited); open questions go to the language model, answering only from the field's computed
  facts (profile, plan, whole-farm totals, crop-specific rotations) with the Number Auditor on every reply.
- Model choice tested on NVIDIA Build: Nemotron-3 Ultra gave natural Egyptian Arabic in ≈6 s; faster models garbled tool
  calls or dialect. OpenCode's free Big Pickle is blocked outside OpenCode (HTTP 429/403).
- Offline engine: number words normalised («خمسة فدان»), a crop named in a question is not taken as the farmer's rotation,
  priorities only when stated.

## 0.6.0 — 15 Nov 2026: AI-driven planning on NASA-trained models
- **Plan Mode** (`backend/plan_agent.py`, `backend/planner.py`, `frontend/plan.js`, `/api/plan`, `/api/plan/chat`): talk or type;
  the agent interviews the farmer (crops, area, salinity, canal reliability, priorities), remembers the farm, and builds a
  three-year plan by searching rotations × summer sowing (−14/0/+14 d) × water strategy (full / 85 %) through the FAO-56
  engine with price and canal-shortfall Monte Carlo. "Keep rice", "less water", "I have 3 feddans" re-plan in ≈2 s.
  Claude tool-use engine behind the Number Auditor when a key is set; offline Egyptian-Arabic/English rule engine otherwise.
- **Field Pulse v2**: trained on ≈1,200 Nile Delta cropland pixels (MODIS NDVI decoded from NASA GIBS with NASA's colour map,
  error 0.002 vs ORNL MOD13Q1) + 12 ORNL fields, 482,744 samples. Unseen seasons: +44 % vs persistence, +21 % vs best
  baseline, 80 % coverage; 7.7 km spatial blocks: +49 % / +28 %; independent ORNL fields: +47 %, 82 % coverage; physics
  inputs worth 27 %. Vectorised feature builder (15× faster).
- **Field productivity index**: each field's MODIS peak greenness vs 6.8 M Delta pixel-seasons scales its expected yields.
- **Honest ranges**: profit now includes price variability (per-crop CV), summer canal shortfalls, and FAO-29 salt
  tolerance (Maas–Hoffman); irrigated ranges are no longer flat. New inputs `salinity_ece`, `canal_short_prob`.
- **Independent evidence**: `qa/et_validation.py` (water engine vs MODIS MOD16 ET) and `qa/analog_skill.py` (pre-season
  analog weighting tested; no skill, so equal weights kept).
- Field alerts (`/api/alerts`, spoken) and consent-based outcome log (`/api/outcomes`) to collect labels for the next models.
- `scripts/gibs_fetch.py`, `scripts/fetch_power_grid.py`, `scripts/ndvi_peers.py`.
- **Prithvi-EO-2.0-300M-TL** (NASA–IBM foundation model, Apache-2.0) downloaded to data/models/prithvi (1.33 GB, git-ignored);
  `backend/prithvi.py` loads the encoder and turns multi-date HLS chips into field embeddings; crop-type head waits for
  HLS imagery and labelled fields; `scripts/prithvi_check.py`; `/api/prithvi/status`.
- Considered and not built: a machine-learned emulator of the water balance; the exact engine already searches a plan in ≈2 s.

## 0.5.0 — 14 Nov 2026: our own model, voice assistant, agent board
- **Field Pulse** (`backend/pulse.py`, `qa/pulse_train.py`, `/api/pulse`): a hybrid physics + machine-learning model
  trained on MODIS NDVI and NASA POWER. Gradient-boosted quantile trees; inputs include an FAO-56 bucket driven by an NDVI
  crop coefficient. It forecasts greenness 16 and 32 days ahead and flags images the weather does not explain (where to send
  the Scout). Tested on held-out seasons and held-out fields: 45% better than persistence, 81% of outcomes in the 80% range
  after split-conformal calibration. The physics inputs cut error by 10%.
- **Voice assistant** (`backend/chat.py`, `frontend/chat.js`, `/api/chat`, `/api/stt`): speak in Egyptian Arabic or English.
  Local Whisper (or the browser) turns speech into text; the assistant calls the replay, 16-day planner, Field Pulse, time
  machine, prices and robot state, and answers with an Egyptian neural voice. Works offline with a rules engine; with an API
  key, Claude chooses the tools and a number auditor rejects any figure no tool produced.
- `scripts/fetch_training.py`: 45 cropland points across Egypt for more training data
- `AGENTS.md`, `CLAUDE.md`, `CONTINUE.md`, `agents/` board (structure adapted from Yaseen Abdelal's repo); `tests/test_agents.py`
- `/methods`: new sections on Field Pulse and the voice assistant, with live numbers

## 0.4.0 — 14 Nov 2026: time machine, canal mode, Egyptian voice, methods page
- **Time machine** (`/api/timemachine`): MODIS NDVI says, season by season since 2015, whether this field was green or bare;
  each season is replayed on that year's real NASA POWER weather for the farmer's crops and for the suggestion; running
  totals of water saved and extra profit
- **Canal mode** (`/api/canal`): neighbours on one canal pick among rotations within 10 points of their own best and
  stagger summer sowing by ±14 days to cut the canal's peak weekly demand (demo canal: 17,374 → 7,822 m³, −55 %)
- **Egyptian Arabic voice** (`/api/speak`): Microsoft Edge neural voices ar-EG-Salma / ar-EG-Shakir via edge-tts, free,
  no key, MP3 cached; the advice is written in Egyptian colloquial Arabic; browser speech is the fallback
- **Lenses now differ**: farmer (next irrigation, scout, time machine, canal), investor (stress-tested profit, profit
  distribution, prices, canal), scientist (backtest, equations, validation)
- **Stress test** (`/api/sensitivity`): the same three rotations re-run under price ±20 %, dry, hot, and hot+dry+cheap
- **Methods page** (`/methods`): how it works in plain language, with live numbers from the validation and backtest
- Field-notebook visual style throughout; wording fixes

## 0.3.0 — 14 Nov 2026: backtest, look-ahead, map-first design
- qa/backtest.py: last three seasons, forecast from earlier years only, CRPS vs 'same as last year' and long-term mean
- Climate-adjusted replay (site Tmax trend), adopted because it wins the backtest
- 16-day irrigation planner (Open-Meteo forecast + FAO-56 balance) and SEAS5 seasonal outlook (context only)
- Map-first interface: sheet + full-screen map, tool rail, layer panel, timeline bar; field-notebook styling, no emoji
- Fixes: Council hidden in Simple mode; cotton sown 25 Mar (inside the verified window); Gharbia default rotation
- Danger windows: zero-MAD fallback (from Yaseen Abdelal's danger.py)
- docs/SAMPLE_CASES.md for pitch rehearsal

## 0.2.0 — 14 Nov 2026: merge with the AgroTwin scaffold + product map

Merged from Yaseen Abdelal's AgroTwin repo (github.com/Yaseen-Saad/AgroTwin):
- NRCS curve-number runoff (extended here to per-soil, per-cover curve numbers from USDA TR-55)
- FAO-56 Table 12 crop-coefficient corrections (wheat initial 0.70, berseem 0.40 / 0.90 / 0.85)
- severe-deficit days separate from stress days
- the frozen v1 contracts (`contracts/v1`); `POST /api/v1/result` emits the v1 result and is schema-tested

Kept from this engine: the vectorised replay, beam search and ranking, Scout fusion with twin-experiment
calibration, quoted price sources, the validation wall, the Council and Number Auditor, and the Field Card.
Not carried over: the fixture-only Next.js front end and its static SVG map (superseded by the live map below).

New product features:
- Simple / Advanced modes; a guided 3-step flow in Simple mode
- Interactive map: live NASA GIBS layers (NDVI, SMAP root-zone soil moisture, IMERG rain, land-surface
  temperature, true colour) with a date picker and time-lapse, official legends, place search (Arabic and
  English), locate-me, a click-anywhere inspector (`GET /api/point`)
- Draw the field boundary → area in feddans and totals for the whole farm
- My farms: saved fields, boundaries and plan history (`/api/farms`)
- Installable web app (manifest and network-first service worker)
- Fusion calibration now also bounds every reading horizon, not just the average

## 0.1.0 — 14 Nov 2026: AgroTwin engine
Daily FAO-56 replay since 1991, Harvest Barcode, Scout fusion, validation wall, three lenses, Council, Field Card.
