# Farmland check vs OpenStreetMap land use

_Computed by `python qa/land_check.py` (0.0 min). Labels: OpenStreetMap land-use polygons drawn by people (independent of the satellites), the most interior point of each, sampled across six regions of Egypt._

| measure | value |
|---|---|
| points tested | 240 (+0 where no source answered) |
| **false farmland** (town, water or desert called farmland) | **2.5%** of 160 |
| **false rejection** (OSM farmland called not-farmland) | **7.5%** of 40 |
| farmland recognised as farmland | 82.5% |
| accuracy where the check gave a verdict | 92.6% |
| asked the farmer to confirm (uncertain) | 10.4% |

| OSM label | n | farmland | uncertain | not farmland |
|---|---|---|---|---|
| farmland | 40 | 33 | 4 | 3 |
| orchard | 40 | 17 | 14 | 9 |
| residential | 40 | 0 | 1 | 39 |
| industrial | 40 | 2 | 0 | 38 |
| water | 40 | 0 | 4 | 36 |
| sand_desert | 40 | 2 | 2 | 36 |

## Disagreements (for a human to look at: OSM can be out of date too)

| OSM label | region | lat, lon | check said | 10 m map at the point |
|---|---|---|---|---|
| farmland | Upper Egypt | 25.62567, 32.69015 | not_farmland | bare / sparse vegetation |
| farmland | Sinai and Canal | 30.35133, 33.21342 | not_farmland | cropland |
| farmland | North coast | 31.50849, 25.5334 | not_farmland | bare / sparse vegetation |
| orchard | Sinai and Canal | 30.29532, 32.60661 | not_farmland | bare / sparse vegetation |
| orchard | Middle Egypt | 29.1833, 30.8787 | not_farmland | bare / sparse vegetation |
| orchard | West Delta new lands | 30.63418, 29.8976 | not_farmland | bare / sparse vegetation |
| orchard | West Delta new lands | 30.5573, 30.03341 | not_farmland | bare / sparse vegetation |
| orchard | Sinai and Canal | 31.05736, 33.79239 | not_farmland | bare / sparse vegetation |
| orchard | Middle Egypt | 29.57984, 30.93988 | not_farmland | bare / sparse vegetation |
| orchard | Sinai and Canal | 29.93793, 33.76949 | not_farmland | bare / sparse vegetation |
| orchard | Sinai and Canal | 30.75989, 32.42947 | not_farmland | bare / sparse vegetation |
| orchard | Sinai and Canal | 30.09098, 32.62551 | not_farmland | bare / sparse vegetation |
| industrial | Middle Egypt | 29.1495, 30.95685 | farmland | cropland |
| industrial | Middle Egypt | 29.68249, 31.27741 | farmland | cropland |
| sand_desert | Nile Delta | 30.39803, 31.9157 | farmland | bare / sparse vegetation |
| sand_desert | Middle Egypt | 29.58262, 30.90038 | farmland | cropland |

Orchards count as right when called farmland or uncertain: AgroTwin's plans cover field crops, and trees are flagged.
