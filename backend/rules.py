"""Where a crop may not be suggested, and why: laws and hard agronomic limits, each with its source.

1. Rice is legal only in the governorates listed by the Ministry of Water Resources and Irrigation each season
   (Decision No. 32 of 2026, Official Gazette 20 April 2026: 724,200 feddans in the listed Delta governorates; growing
   rice elsewhere is banned and fined). The list below is the nine governorates of recent decrees.
2. Groundnut needs loose, friable, medium or light soil: "heavy textures cause problems in lifting the crop at harvest"
   (FAO Land & Water, crop information: groundnut). Not suggested on clay or clay loam.
Governorates come from geoBoundaries EGY ADM1 (OpenStreetMap contributors, ODbL), bundled in backend/models/.
Outside Egypt no Egyptian law is applied.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

GEO = Path(__file__).resolve().parent / "models" / "egypt_governorates.geojson"
GEO_SOURCE = "quoted:geoBoundaries EGY ADM1 (OpenStreetMap contributors, ODbL)"

AR = {"Al Sharqia": "الشرقية", "Alexandria": "الإسكندرية", "Aswan": "أسوان", "Asyut": "أسيوط", "Beheira": "البحيرة", "Beni Suef": "بني سويف",
      "Cairo": "القاهرة", "Dakahlia": "الدقهلية", "Damietta": "دمياط", "Faiyum": "الفيوم", "Gharbiyya": "الغربية", "Giza": "الجيزة",
      "Ismailia": "الإسماعيلية", "Kafr el-Sheikh": "كفر الشيخ", "Luxor": "الأقصر", "Matrouh": "مطروح", "Minya": "المنيا", "Monufia": "المنوفية",
      "New Valley": "الوادي الجديد", "North Sinai": "شمال سيناء", "Port Said": "بورسعيد", "Qalyubia": "القليوبية", "Qena": "قنا",
      "Red Sea": "البحر الأحمر", "Sohag": "سوهاج", "South Sinai": "جنوب سيناء", "Suez": "السويس"}

RICE_ALLOWED = {"Alexandria", "Beheira", "Gharbiyya", "Kafr el-Sheikh", "Dakahlia", "Damietta", "Al Sharqia", "Ismailia", "Port Said"}
RICE_SOURCE = ("quoted:Ministry of Water Resources and Irrigation Decision No. 32 of 2026 (Official Gazette, 20 Apr 2026); "
               "https://www.elwatannews.com/news/details/7820108")
GROUNDNUT_SOURCE = "quoted:FAO Land & Water, crop information: groundnut (https://www.fao.org/land-water/databases-and-software/crop-information/groundnut/en/)"
HEAVY = {"clay", "clay_loam"}


def _clean(name: str) -> str:
    return name.replace(" Governorate", "").replace(" Governate", "").strip()


@lru_cache(maxsize=1)
def _features():
    if not GEO.exists():
        return []
    out = []
    for f in json.loads(GEO.read_text())["features"]:
        g = f["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        rings = [p[0] for p in polys]
        xs = [x for r in rings for x, _ in r]
        ys = [y for r in rings for _, y in r]
        out.append((_clean(f["properties"]["shapeName"]), polys, (min(xs), min(ys), max(xs), max(ys))))
    return out


def _in_ring(x, y, ring):
    c = False
    for i in range(len(ring)):
        x1, y1 = ring[i]
        x2, y2 = ring[i - 1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1 + 1e-15) + x1:
            c = not c
    return c


def governorate(lat: float, lon: float) -> dict | None:
    for name, polys, (x0, y0, x1, y1) in _features():
        if not (x0 <= lon <= x1 and y0 <= lat <= y1):
            continue
        for poly in polys:
            if _in_ring(lon, lat, poly[0]) and not any(_in_ring(lon, lat, h) for h in poly[1:]):
                return dict(name=name, name_ar=AR.get(name, name), source=GEO_SOURCE)
    return None


def for_site(lat: float, lon: float, soil_class: str, country: str | None = None) -> dict:
    """{'governorate': …, 'exclude': {crop: reason}} — crops the engine will not suggest at this point."""
    gov = governorate(lat, lon)
    ex = {}
    if gov and gov["name"] not in RICE_ALLOWED:
        ex["rice"] = dict(kind="law", en=f"Rice is not permitted in {gov['name']} (rice areas set by Decision No. 32 of 2026)",
                          ar=f"زراعة الرز مش مسموحة في {gov['name_ar']} (مساحات الرز بقرار رقم ٣٢ لسنة ٢٠٢٦)", source=RICE_SOURCE)
    if soil_class in HEAVY:
        ex["groundnut"] = dict(kind="soil", en="Groundnut is hard to harvest from heavy clay soil",
                               ar="الفول السوداني صعب يتقلع من الأرض الطينية التقيلة", source=GROUNDNUT_SOURCE)
    return dict(governorate=gov, exclude=ex)
