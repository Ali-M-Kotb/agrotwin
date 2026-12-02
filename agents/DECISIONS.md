# Decision log (append-only)

## DEC-001 · Merge rather than restart (14 Nov)
Kept this engine (vectorised replay, fusion, validation wall) and adopted from Yaseen's repo the curve-number runoff,
FAO Table 12 Kc values and the v1 contracts. Reason: our engine was further along; theirs had better-verified coefficients.

## DEC-002 · Robot readings only re-weight this season (14 Nov)
The twin experiment showed re-weighting the 3-year outcome was overconfident (coverage 0.57 vs 0.75).

## DEC-003 · Climate-adjust the replay (14 Nov)
Past years are warmed by the site's own Tmax trend because it wins the backtest (irrigation error −29%).

## DEC-004 · Train our own model: Field Pulse (14 Nov)
"Connecting APIs is not a project." We chose a model with real labels (MODIS NDVI) and an honest test (held-out seasons and
held-out fields) over a crop-type or yield model with no ground truth. Hybrid inputs (FAO-56 bucket driven by NDVI) earn
their place: removing them makes the model 10% worse. Ranges are conformal-calibrated.

## DEC-005 · Voice assistant: rules first, Claude optional (14 Nov)
On stage there may be no internet or API key, so a keyword router for Egyptian Arabic answers by default; Claude chooses
tools when a key exists, and any number it says that no tool produced sends the answer back to the rules engine.
Speech recognition runs locally (faster-whisper small) so farmers' voices never leave the laptop.

## DEC-006 · Egyptian voice = Microsoft Edge neural voices via edge-tts (14 Nov)
Free and no key, and the only free ar-EG neural voices we found. Non-NASA, disclosed; MP3s cached; the browser voice is the fallback.

## DEC-007 · No ML emulator of the water balance (15 Nov)
The exact FAO-56 engine searches a full plan (≈28 options) in about 2 s. A learned surrogate would add error without a
user-visible benefit; AI effort went to models with real labels (Field Pulse v2) and to Plan Mode.

## DEC-008 · MODIS via GIBS colour-map decoding (15 Nov)
ORNL's MODIS service was unreachable. NASA GIBS tiles decode exactly through NASA's published colour map (0.005 NDVI bins);
verified against ORNL values (error 0.002). Kept total download under 100 MB (3 tiles, 2018–2026).

## DEC-009 · Equal weights for past years (15 Nov)
Pre-season analog weighting (NASA POWER Aug–Sep heat and soil wetness) showed no skill (−0.5% CRPS) in leave-one-year-out tests,
so all 32 years keep equal weight. SEAS5 stays context-only (no hindcasts for bias correction).

## DEC-010 · Cloud models without new services (2 Dec)
The leaf model runs on Vercel as an int8 ONNX export of the same checkpoint (22 MB, identical top-1 answers to PyTorch on 495 held-out
images) instead of a separate GPU host. Whisper runs in the visitor's browser (transformers.js) instead of a server: Vercel functions
cannot hold it, and a browser model keeps audio on the device. Robot uploads on the public site need AGROTWIN_TOKEN.

## DEC-011 · Farmland check from three independent records (2 Dec)
A single map is not enough for advice farmers depend on: ESA WorldCover (10 m, 2021) misses land reclaimed since, MODIS land
cover (500 m) is too coarse at field edges, greenness alone can be fooled. Two maps agreeing on cropland, or repeated crop
seasons in the greenness record, make farmland; built-up, water or never-green bare land rule a point out. Thresholds are
named assumptions; qa/land_check.py measures the result against OpenStreetMap land use. The farmer can override, flagged.

## DEC-012 · Fewer crops rather than guessed prices (2 Dec)
FAOSTAT producer prices inflated to 2026 overstated vegetables (onion 13,600 EGP/t vs 3,500–7,500 reported in 2026), so
2026 quotes are used where found and crops without a trustworthy farm-gate price (cabbage, watermelon, sesame) were left out.

## DEC-013 · Coordinate water AND markets (2 Dec)
Planned alone, every farm in the demo canal picked carrots (100 % of the land): a price crash. Group coordination now
penalises any perishable crop above 40 % of the group's area per season (assumption:market_cap), alongside the canal peak.
